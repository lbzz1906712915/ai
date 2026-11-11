import { Plugin } from "@opencode/plugin"

// 内置 websearch 的自定义供应商：接本机守护托管的 open-websearch（baidu/bing，免密钥）。
// 根因：OpenCode 内置 websearch 只认 exa/firecrawl/parallel/tavily/tinyfish 五家，
// 未配置任何一家时报 "Web search cancelled"。此插件注册供应商
// "openwebsearch"（走守护工具面 GET http://127.0.0.1:8888/v1/search，
// 与 MCP guard_search_web 同一条路、同一份引擎允许清单）并设为默认。
interface SearchResponse {
  ok?: boolean
  error?: { code?: string; message?: string } | null
  data?: {
    engines?: string[]
    count?: number
    seconds?: number
    results?: Array<{
      title?: string
      url?: string
      description?: string
      source?: string
      engine?: string
    }>
  }
  partialFailures?: Array<{ message?: string; error?: string; count?: number }>
}

export default Plugin.define({
  id: "openwebsearch",
  async setup(ctx) {
    await ctx.websearch.transform((editor) => {
      editor.add({
        id: "openwebsearch",
        name: "Open Web Search（守护托管）",
        execute: async ({ query }, { signal }) => {
          const url =
            "http://127.0.0.1:8888/v1/search?q=" +
            encodeURIComponent(query) +
            "&limit=8"
          const res = await fetch(url, { signal, headers: { Accept: "application/json" } })
          if (!res.ok) {
            throw new Tool.Error({ message: `open-websearch HTTP ${res.status}` })
          }
          const body = (await res.json()) as SearchResponse
          if (body.error) {
            throw new Tool.Error({
              message: `open-websearch ${body.error.code}: ${body.error.message ?? ""}`,
            })
          }
          const results = body.data?.results ?? []
          return results.map((r) => ({
            url: r.url ?? "",
            title: r.title ?? "",
            content: r.description ?? "",
            time: {},
          }))
        },
      })
      editor.default.set("openwebsearch")
    })
  },
})
