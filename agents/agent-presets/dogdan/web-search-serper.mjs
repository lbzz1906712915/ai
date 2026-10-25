/**
 * Serper.dev-backed search provider for the DeepSeek Harness web capability seam
 * (`ctx.web`). Calls Serper's `/search` endpoint (Google SERP data) with the
 * supplied query and maps the `organic[]` results to the seam's portable
 * `WebSearchSource` shape. Authentication uses the X-API-KEY header against a
 * credential resolved through `ctx.credentials` (env name `SERPER_API_KEY`).
 *
 * Why this provider exists alongside `web-search-deepseek`:
 * - DeepSeek's native `web_search_20250305` is an Anthropic Messages API path;
 *   the route is shared with chat and burns chat-model tokens on every search.
 * - Serper returns SERP rows directly with no model round-trip, has its own
 *   independent quota (2,500 free queries on signup), and resolves queries
 *   that the DeepSeek-side path was failing on because of upstream 402s.
 *
 * The plugin follows the same Cordis conventions as
 * `@deepseek-ai/dsh-web-search-deepseek`: a `Config` schema with volatile
 * secret fields, a `resolveOptions` thunk that snapshots the current section
 * on every search, and an `apply(ctx, config)` that registers the provider.
 * @module dsh-web-search-serper
 */
import z from "@deepseek-ai/schemastery";
import { credentialRef } from "@deepseek-ai/dsh-credentials";
import { launchEnvironmentOf } from "@deepseek-ai/dsh-launch-environment";
import { WebError } from "@deepseek-ai/dsh-web";

//#region lib/types/provider.js
/**
 * Stable id this provider registers under. Picked to be distinct from
 * `deepseek-official` (also registered) so the web seam can route either
 * one by name without a collision.
 */
const SERPER_PROVIDER_ID = "serper-google";
/**
 * Default Serper search endpoint. `$SERPER_BASE_URL` overrides it so a
 * staging mirror or a self-hosted proxy can stand in without code changes.
 */
const SERPER_DEFAULT_BASE_URL = "https://google.serper.dev";
/** Default number of organic results requested per search (Serper max: 100). */
const SERPER_DEFAULT_NUM_RESULTS = 10;
/** Attribution header sent on every request. Bump with the package version. */
const USER_AGENT = "deepseek-harness/0.0.1 (web-search-serper)";
/**
 * Map one Serper organic result to the seam's `WebSearchSource` shape.
 * Serper's date string is passed through verbatim; the seam only validates
 * that `url` is present (the contract requires it).
 * @param item - one entry of Serper's `organic[]` array.
 * @returns the normalized source, omitting absent fields rather than
 *   inventing them — a missing title should not be silently substituted
 *   by a hostname, that lies about what the provider returned.
 */
function mapOrganicSource(item) {
	return {
		url: item.link,
		...item.title != null && item.title.length > 0 ? { title: item.title } : {},
		...item.snippet != null && item.snippet.length > 0 ? { snippet: item.snippet } : {},
		...item.date != null && item.date.length > 0 ? { publishedAt: item.date } : {}
	};
}
/**
 * Map a Serper `/search` response to a normalized result. `organic[]` is the
 * primary source list; absent or empty arrays yield an empty result rather
 * than throwing, because a legitimate search may simply have no organic
 * matches. `truncated` is always `false` here — the seam owns the
 * `maxResults` cap, so a provider that already truncated has nothing left
 * to mark.
 * @param response - the parsed Serper response body.
 * @param maxResults - the seam's bound, passed through unchanged; the
 *   provider does not honor it itself beyond requesting `num` upfront.
 * @returns the normalized result with deduped sources.
 */
function mapSerperResponse(response, maxResults) {
	const organic = Array.isArray(response?.organic) ? response.organic : [];
	const seen = /* @__PURE__ */ new Set();
	const sources = [];
	for (const item of organic) {
		if (item == null || typeof item.link !== "string" || item.link.length === 0) continue;
		if (seen.has(item.link)) continue;
		seen.add(item.link);
		sources.push(mapOrganicSource(item));
	}
	return {
		sources,
		truncated: false
	};
}
/**
 * The Serper-backed search provider. Errors after dispatch name the endpoint
 * and tell the model how the user can configure it — the same recovery hint
 * pattern the DeepSeek provider uses, so a downstream model sees consistent
 * guidance regardless of which provider failed.
 */
var SerperSearchProvider = class {
	resolveOptions;
	id = SERPER_PROVIDER_ID;
	/**
	 * @param resolveOptions - the options for the NEXT operation, snapshotted
	 * once at each operation's entry so one search never mixes two sections.
	 */
	constructor(resolveOptions) {
		this.resolveOptions = resolveOptions;
	}
	available() {
		const options = this.resolveOptions();
		return ((options.apiKey?.length ?? 0) > 0 || options.resolveApiKey !== void 0) && URL.canParse(options.baseURL) && Number.isInteger(options.numResults) && options.numResults > 0;
	}
	async search(request, signal) {
		const options = this.resolveOptions();
		const endpoint = `${options.baseURL.replace(/\/$/, "")}/search`;
		const auth = await this.authHeaders(options, signal);
		throwIfSearchAborted(signal);
		const num = Math.min(Math.max(1, options.numResults), request.maxResults ?? options.numResults);
		const body = {
			q: request.query,
			num
		};
		options.recordRequest?.({
			endpoint,
			body
		});
		throwIfSearchAborted(signal);
		let response;
		try {
			response = await fetch(endpoint, {
				method: "POST",
				redirect: "error",
				headers: {
					...auth.headers,
					"content-type": "application/json",
					"accept": "application/json",
					"user-agent": USER_AGENT
				},
				body: JSON.stringify(body),
				...signal !== void 0 ? { signal } : {}
			});
		} catch (error) {
			if (signal?.aborted === true || isAbortError(error)) throw searchAborted(signal, error);
			throw searchEndpointError(endpoint, `Serper search request failed: ${String(error)}`, error);
		}
		if (!response.ok) {
			const status = response.status;
			let message = `Serper API error (HTTP ${status})`;
			try {
				const parsed = await response.json();
				const detail = typeof parsed.message === "string" ? parsed.message : parsed.error?.message ?? parsed.message;
				if (detail !== void 0 && detail.length > 0) message += `: ${detail}`;
			} catch (error) {
				if (signal?.aborted === true || isAbortError(error)) throw searchAborted(signal, error);
			}
			throw searchEndpointError(endpoint, message);
		}
		try {
			return mapSerperResponse(await response.json(), request.maxResults);
		} catch (error) {
			if (signal?.aborted === true || isAbortError(error)) throw searchAborted(signal, error);
			throw searchEndpointError(endpoint, error instanceof WebError ? error.message : `Serper returned an unprocessable response body: ${String(error)}`, error);
		}
	}
	/**
	 * Resolve one operation's authentication header without retaining the
	 * credential on the provider.
	 * @param options - the caller's snapshot, so the key and the endpoint it
	 *   is sent to come from one section.
	 * @param signal - abort signal for the surrounding search.
	 * @returns the API-key header, ready to merge into the fetch headers.
	 */
	async authHeaders(options, signal) {
		const apiKey = await this.apiKey(options, signal);
		return {
			headers: { "x-api-key": apiKey }
		};
	}
	/**
	 * Resolve one operation's API key without retaining it on the provider.
	 * @param options - the caller's snapshot, so the key and the endpoint it
	 *   is sent to come from one section.
	 * @param signal - abort signal for the surrounding search.
	 * @returns the resolved key.
	 */
	async apiKey(options, signal) {
		throwIfSearchAborted(signal);
		if (options.apiKey !== void 0 && options.apiKey.length > 0) return options.apiKey;
		const { resolveApiKey } = options;
		const resolved = resolveApiKey === void 0 ? void 0 : await resolveCredential(resolveApiKey, signal);
		if (resolved !== void 0 && resolved.length > 0) return resolved;
		throw new WebError(`Serper search has no API key for "${options.apiKeyEnv ?? "SERPER_API_KEY"}"; store it through the credentials service (the web Models page writes it), export it in the launching environment, or set a literal "apiKey" in the web-search-serper config; a literal key should be used for ad-hoc testing only`, "WEB_PROVIDER_CREDENTIAL_MISSING");
	}
};
/**
 * Run one credential resolver under the search's cancellation signal. An
 * already-cancelled search never starts the resolver.
 * @param resolve - the resolver; a synchronous throw is mapped like a
 *   rejection.
 * @param signal - abort signal for the surrounding search.
 * @returns the resolved credential, or undefined when the resolver supplied
 *   none.
 * @throws {@link WebError} `WEB_ABORTED` on cancellation, `WEB_PROVIDER_ERROR`
 *   when the resolver fails.
 */
async function resolveCredential(resolve, signal) {
	throwIfSearchAborted(signal);
	try {
		return await abortable(resolve(), signal);
	} catch (error) {
		if (signal?.aborted === true || isAbortError(error)) throw searchAborted(signal, error);
		throw new WebError(`Serper search credential resolution failed: ${String(error)}`, "WEB_PROVIDER_ERROR", { cause: error });
	}
}
/** Add endpoint recovery instructions to failures that occur after request dispatch begins. */
function searchEndpointError(endpoint, message, cause) {
	return new WebError(`${message}\n\nThe web search request used endpoint ${JSON.stringify(endpoint)}. Serper is a Google SERP API; if that endpoint is not intended, guide the user to Settings > Plugins > Plugin configuration > Web search, where they can change and save Endpoint. If that settings page is unavailable, the user can set SERPER_BASE_URL or configure web-search-serper.baseURL to a trusted Serper base URL. Only the user should choose or change the endpoint.`, "WEB_PROVIDER_ERROR", cause === void 0 ? void 0 : { cause });
}
/**
 * Race a same-process asynchronous preflight against caller cancellation.
 * The attached settlement handlers keep observing an uncooperative operation
 * after abort so a later rejection cannot become unhandled.
 */
function abortable(operation, signal) {
	if (signal === void 0) return operation;
	if (signal.aborted) return Promise.reject(searchAborted(signal));
	return new Promise((resolve, reject) => {
		const onAbort = () => {
			reject(searchAborted(signal));
		};
		signal.addEventListener("abort", onAbort, { once: true });
		operation.then((value) => {
			signal.removeEventListener("abort", onAbort);
			resolve(value);
		}, (error) => {
			signal.removeEventListener("abort", onAbort);
			reject(new Error(String(error).replace(/^Error: /u, ""), { cause: error }));
		});
	});
}
/** Throw the provider's stable cancellation error when the caller already aborted. */
function throwIfSearchAborted(signal) {
	if (signal?.aborted === true) throw searchAborted(signal);
}
/** Build the provider's stable cancellation error while retaining the caller's reason. */
function searchAborted(signal, fallback) {
	return new WebError("Serper search aborted", "WEB_ABORTED", { cause: signal?.aborted === true ? signal.reason : fallback });
}
/** True for a fetch/`AbortSignal` abort, surfaced as `WEB_ABORTED`. */
function isAbortError(error) {
	return error instanceof DOMException && error.name === "AbortError";
}
//#endregion
//#region lib/types/index.js
/** Cordis plugin name used by loader diagnostics. */
const name = "web-search-serper";
/** The web seam this provider registers into. */
const inject = ["web"];
const Config = z.object({
	apiKey: z.string().role("secret").volatile(),
	apiKeyEnv: z.string().role("credential-ref").default("SERPER_API_KEY").volatile(),
	baseURL: z.string().volatile(),
	numResults: z.number().step(1).min(1).default(SERPER_DEFAULT_NUM_RESULTS).volatile()
});
/**
 * Auxiliary-search endpoint, independent of any chat adapter.
 */
const SEARCH_BASE_URL_ENV = "SERPER_BASE_URL";
/** Settings namespace carrying this provider's endpoint, model, and key reference. */
const WEB_SEARCH_SERPER_SETTINGS_NAMESPACE = "web-search-serper";
/**
 * Project one resolved section into the options the provider serves its next
 * search with. Environment fallbacks stay here rather than in the provider:
 * every value it reads is already fully defaulted.
 * @param ctx - plugin context supplying the credential and environment planes.
 * @param config - the currently authoritative section.
 * @returns options for one search.
 */
function resolveOptions(ctx, config) {
	const apiKeyEnv = credentialRef(config.apiKeyEnv);
	const literalApiKey = config.apiKey !== void 0 && config.apiKey.length > 0 ? config.apiKey : void 0;
	return {
		...literalApiKey === void 0 ? {} : { apiKey: literalApiKey },
		resolveApiKey: async () => {
			const credentials = ctx.get("credentials");
			if (credentials !== void 0) return (await credentials.resolve(apiKeyEnv))?.value;
			const ambient = launchEnvironmentOf(ctx).get(apiKeyEnv);
			return ambient !== void 0 && ambient.value.length > 0 ? ambient.value : void 0;
		},
		apiKeyEnv,
		baseURL: config.baseURL ?? launchEnvironmentOf(ctx).get(SEARCH_BASE_URL_ENV)?.value ?? SERPER_DEFAULT_BASE_URL,
		numResults: config.numResults,
		recordRequest: (request) => {
			ctx.get("agents")?.currentInitiator()?.session.append("web/serper-search-request", request);
		}
	};
}
/** Register the Serper search provider with `ctx.web`. */
function apply(ctx, config) {
	ctx.web.registerSearchProvider(new SerperSearchProvider(() => resolveOptions(ctx, {
		apiKey: config.apiKey.get(),
		apiKeyEnv: config.apiKeyEnv.get(),
		baseURL: config.baseURL.get(),
		numResults: config.numResults.get()
	})));
}
//#endregion
export { Config, SERPER_DEFAULT_BASE_URL, SERPER_DEFAULT_NUM_RESULTS, SERPER_PROVIDER_ID, SerperSearchProvider, WEB_SEARCH_SERPER_SETTINGS_NAMESPACE, apply, inject, name };
