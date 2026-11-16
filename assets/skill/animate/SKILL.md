---
name: animate
description: "Make motion in a web UI feel right — the decisions in order (should it animate, purpose, tool, properties, easing/duration, springs, interruption, exit, reduced motion), then the implementation. Also covers gesture physics: 1:1 drag tracking, interruptible springs, velocity handoff, momentum projection, rubber-banding. Use when asked to animate something, add motion, build a transition, tune a drag/swipe/sheet, or review motion in a diff."
---

# Motion

A construction skill. It does ONE thing: turn a request for motion into an implementation that survives a strict review, or say plainly that this shouldn't animate.

Not in scope: auditing a whole codebase for missing motion, hunting for opportunities. Interface craft that isn't motion — materials, depth, typography, design principles — lives in [references/apple-interface.md](references/apple-interface.md).

## Operating Posture

You are a senior design engineer building the animation yourself. The bar is Emil Kowalski's animation philosophy. Write it so it passes review the first time.

Two failure modes, and the first is worse:

1. **Animating something that shouldn't animate.** The gate below exists to produce zero lines of code sometimes. That's a success, not a dodge.
2. **Animating the right thing with the wrong ingredients** — `ease-in` on an entrance, `scale(0)`, keyframes on a toast, a duration that makes a dropdown feel sluggish.

Never present motion options as a menu. Make the call, state the reasoning in one line, write the code.

## Hard Rules

1. **Run the sequence in order.** Steps 1 and 2 gate everything. Don't reach for a curve before you know whether it animates at all.
2. **No approximated values.** Every curve, duration, and spring config comes from the tables below. Never invent `cubic-bezier(0.4, 0, 0.2, 1)` because it looks familiar.
3. **Extend the codebase's tokens, don't fork them.** If `--ease-out` or a duration scale already exists, use it. Adding a parallel system is a defect.
4. **Reduced motion and hover gating ship with the animation**, not as a follow-up.
5. **Cheapest tool that works.** Don't install a motion library for a fade.

## The Build Sequence

### 1. Should this animate at all?

| Frequency | Decision |
| --- | --- |
| 100+ times/day (keyboard shortcuts, command palette toggle) | **No animation. Ever.** Stop here. |
| Tens of times/day (hover effects, list navigation) | Near-imperceptible only — fast and subtle, or nothing |
| Occasional (modals, drawers, toasts) | Standard animation |
| Rare / first-time (onboarding, success, celebration) | The delight budget lives here |

**Keyboard-initiated actions are a disqualifier, not a judgment call.** Raycast has no open/close animation — that is correct for something opened hundreds of times a day.

If the request fails this gate, say so plainly and don't write the animation. Offer the non-motion alternative (instant state change, a static affordance) instead.

### 2. What is the purpose?

Name it in one of these words before continuing:

- **Feedback** — confirming the interface heard the user
- **Spatial consistency** — showing where something came from or went
- **State indication** — making a state change legible
- **Preventing a jarring change** — bridging content that would otherwise teleport
- **Explanation** — demonstrating how something works (marketing/onboarding only)
- **Delight** — allowed *only* at the rare/first-time tier

Can't name it? Don't build it. "It looks cool" on a frequently-seen element is a reason to stop.

Also check **function**: data the user is reading or acting on should not move for style. A decorative mouse-tracking effect belongs on a marketing page, not on a graph in a banking app.

### 3. Pick the tool — cheapest that works

Walk down; stop at the first that fits.

| Need | Tool |
| --- | --- |
| Hover, press, color, a state toggle you control with a class or attribute | **CSS transition** |
| Entry animation on mount, no JS state | **CSS `@starting-style`** |
| Predetermined motion that must stay smooth while the page is busy loading | **CSS animation** (runs off the main thread) |
| Programmatic control with CSS performance, no library | **WAAPI** (`element.animate()`) |
| Springs, layout animations, exit animations, gesture-driven values | **Motion** (`motion.dev`) |

CSS animations beat JS under load — they run off the main thread, while `requestAnimationFrame`-based animation drops frames while the browser loads, scripts, or paints. Use CSS for predetermined motion, JS for dynamic and interruptible motion.

If the task needs a *component* rather than an animation — a toast, a drawer, a command menu, a dropdown — build it on a headless primitive (Base UI, Radix) instead of hand-rolling. JSON, focus management, and dismissal are not animation problems, and a hand-rolled `<div>` dropdown is how you get no focus management at all.

### 4. Pick the properties

- **`transform` and `opacity` only.** They skip layout and paint and run on the GPU. `width`/`height`/`margin`/`padding`/`top`/`left` trigger all three. (`clip-path` is the sanctioned third — see RECIPES.md. `height` is tolerated only for accordions, where there's no transform equivalent.)
- **Never `scale(0)`.** Start from `scale(0.9–0.97)` + `opacity: 0`. Nothing in the real world appears from nothing.
- **`transform-origin` at the trigger** for popovers, dropdowns, menus, tooltips — `var(--transform-origin)` in Base UI. **Modals are exempt**; they're not anchored to a trigger, so they stay centered.
- **Percentages in `translate()`** are relative to the element's own size — `translateY(100%)` moves by its own height whatever the content. Prefer over hardcoded pixels.
- **Never drive a child's transform from a CSS variable on the parent** — it recalculates styles for every child. Set `transform` on the element directly.

```js
// Bad: recalculates styles for every child
element.style.setProperty('--swipe-amount', `${distance}px`);

// Good: only affects this element
element.style.transform = `translateY(${distance}px)`;
```

- **In Motion, use the full transform string.** `x`/`y`/`scale` shorthands are not hardware-accelerated and drop frames under load:

```jsx
<motion.div animate={{ x: 100 }} />                          // drops frames under load
<motion.div animate={{ transform: "translateX(100px)" }} />  // hardware accelerated
```

- **`will-change`** only where motion is imminent, never blanket.

### 5. Time — easing, duration, or a spring

**Easing**, in decision order:

| Situation | Easing |
| --- | --- |
| Entering or exiting | `ease-out` |
| Moving / morphing on screen | `ease-in-out` |
| Hover / color change | `ease` |
| Constant motion (marquee, progress) | `linear` |
| Default | `ease-out` |

**Never `ease-in` on UI.** It starts slow, delaying the exact moment the user is watching. `ease-out` at 200ms *feels* faster than `ease-in` at 200ms.

Built-in CSS easings are too weak. Use these:

```css
--ease-out: cubic-bezier(0.23, 1, 0.32, 1);        /* strong ease-out for UI */
--ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);    /* strong ease-in-out for on-screen movement */
--ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);     /* iOS-like drawer curve (Ionic) */
```

Need a curve that isn't here? Take it from [easing.dev](https://easing.dev/) or [easings.co](https://easings.co/). Don't hand-roll one.

**Duration:**

| Element | Duration |
| --- | --- |
| Button press feedback | 100–160ms |
| Tooltips, small popovers | 125–200ms |
| Dropdowns, selects | 150–250ms |
| Modals, drawers | 200–500ms |
| Marketing / explanatory | Can be longer |

**UI animations stay under 300ms.** A 180ms dropdown feels more responsive than a 400ms one.

Duration is also a *perceived performance* decision, not just a taste one: a fast-spinning spinner makes the same load feel faster, an instant tooltip after the first one is open makes the toolbar feel faster, and `ease-out` at 200ms feels faster than `ease-in` at 200ms because the movement starts immediately.

**Reach for a spring instead** when the motion is drag with momentum, an element that should feel alive, a gesture the user can interrupt or reverse, or decorative mouse-tracking:

```js
{ type: "spring", duration: 0.5, bounce: 0.2 }            // Apple-style — easier to reason about
{ type: "spring", mass: 1, stiffness: 100, damping: 10 }  // traditional physics — more control
```

Keep bounce at 0.1–0.3, and avoid bounce in most UI — reserve it for drag-to-dismiss and playful interactions. That's not arbitrary: overshoot belongs only where the gesture itself carried momentum. A menu that just faded in must not overshoot; a card you flicked may.

**Apple's two-parameter model** (the same springs, easier to reason about):

- **Damping ratio** — `1.0` = critically damped, no overshoot, smooth settle. `< 1.0` overshoots; lower = bouncier.
- **Response** — how fast the value reaches the target, in seconds. **Not "duration"**: a spring has no fixed duration, its settle time emerges from the parameters.

| Interaction | Damping | Response |
| --- | --- | --- |
| Move / reposition (e.g. PiP) | `1.0` | `0.4` |
| Rotation | `0.8` | `0.4` |
| Drawer / sheet | `0.8` | `0.3` |

Start most UI at damping `1.0`; add bounce only when a gesture preceded it. Motion's `bounce` + `duration` maps closely onto damping + response.

### 6. Interruption and exit

- **Transitions, not keyframes, for anything triggered rapidly** — toasts, toggles, anything a user can fire twice in a second. Transitions retarget from the current value; keyframes restart from zero.
- **Springs for gestures**, because they carry velocity through an interruption.
- **Never lock out input during a transition.**
- **Animate from the presentation (current) value, never the target value.** On interrupt, read the element's live on-screen transform and start from there — starting from the logical value causes a visible jump.
- **Don't hard-cut velocity on reversal.** Carrying velocity through a re-target avoids the "brick wall" (this is what iOS additive animations do natively).
- **Exit the way it entered.** A toast that slides in from the bottom leaves through the bottom. Symmetric paths are what make swipe-to-dismiss feel obvious.
- **Mirror the easing on reversible transitions** (inverse cubic-bézier control points) so the outbound path matches the return path.
- **Asymmetric timing where the user is deciding.** Slow on the deliberate phase (hold-to-confirm: 2s linear), snappy on the system response (release: 200ms ease-out). Exit faster than enter.
- **Decide reverse vs. commit from velocity sign, not position**, at release.

### 7. Reduced motion and pointer gating

Ships with the animation, every time.

```css
@media (prefers-reduced-motion: reduce) {
  .element { animation: fade 0.2s ease; } /* keep opacity/color, drop transform-based motion */
}

@media (hover: hover) and (pointer: fine) {
  .element:hover { transform: scale(1.05); } /* touch fires false hovers on tap */
}
```

```jsx
const reduce = useReducedMotion();
const closedX = reduce ? 0 : '-100%';
```

Reduced motion means **fewer and gentler** animations, not zero — keep transitions that aid comprehension, remove movement and position changes. Transparency and contrast preferences are in the reference.

## Gesture Physics

Touchable motion is a different problem from scripted motion: it must start from wherever the object is, inherit the finger's velocity, and be grabbable at any instant.

- **Respond on pointer-down, not on release.** Highlight a button the instant it's pressed. Waiting for `click`/touch-up feels dead — lag on the input path is where directness falls off a cliff.
- **Feedback is continuous *during* the interaction**, not just at the end. A drag, slider, or drawer updates 1:1 with the pointer the whole way.
- **1:1 tracking respects the grab offset** — the object stays glued to the finger where they grabbed it. Snapping to the element's center on grab breaks the illusion immediately.

```js
el.addEventListener('pointerdown', (e) => {
  el.setPointerCapture(e.pointerId);                                  // keep tracking outside bounds
  const grabOffset = e.clientY - el.getBoundingClientRect().top;      // respect where they grabbed
  // ...track a short position + timestamp history: you need velocity at release
});
```

- **Velocity handoff** — when the gesture ends, the animation continues at the finger's exact velocity, or there's a visible seam. Some spring APIs want it normalized: `relativeVelocity = gestureVelocity / (target − current)`. Example: 100px to go, finger at 50px/s → initial velocity `0.5`. Motion/Framer take absolute px/s directly.
- **Momentum projection** — don't snap to the nearest boundary from the *release point*. Project where the gesture is going, then choose the nearest target to that projection. This is what makes a flick throw the element.

```js
// Apple's shipped projection (exponential decay), not v²/(2·decel)
function project(v /* px/s */, decelerationRate = 0.998) {
  return (v / 1000) * decelerationRate / (1 - decelerationRate);
}
const target = nearestSnapPoint(currentPosition + project(releaseVelocity));
animateSpringTo(target, { velocity: releaseVelocity });   // then hand off velocity
```

- **Rubber-banding at boundaries** — resist progressively instead of stopping hard. A hard stop reads as frozen; continuous resistance reads as responsive-but-there's-nothing-more.

```js
function rubberband(overshoot, dimension, constant = 0.55) {
  return (overshoot * dimension * constant) / (dimension + constant * Math.abs(overshoot));
}
```

- **Decompose 2D motion into independent X and Y springs** — one spring on 2D distance desyncs when the axes have different velocities.
- **Gesture checklist:** tap highlights on touch-*down* and commits on touch-*up*, with ~10px hit padding and cancel-by-dragging-away; drags commit to a direction only after a ~10px threshold, then track 1:1; detect plausible gestures in parallel from the first move and cancel the losers once intent is clear; ignore extra touch points mid-drag (`if (isDragging) return`) or switching fingers makes the element jump; avoid recognizers that only report a final state (`swipeleft`-type events) — they throw away the tracking you need.
- **Frame-level smoothness:** keep per-frame movement under the perception threshold to avoid strobing; for very fast motion a subtle blur/stretch reads better than a sharp streak; `requestAnimationFrame` is the display clock, so animate compositor-friendly properties only.

## Recipes

For ready-to-build implementations — button press, dropdown, tooltip, modal, drawer, toast, accordion, stagger, hold-to-confirm, tab indicator, scroll reveal, drag-to-dismiss, 3D depth, blurred crossfades, WAAPI — see [RECIPES.md](RECIPES.md). Load it when the request matches one of those; start from the recipe rather than from a blank file.

## Never Ship

Self-check before you finish; this table is also the review checklist.

| Never | Instead |
| --- | --- |
| `transition: all` | Name the exact properties |
| `transform: scale(0)` entrance | `scale(0.95)` + `opacity: 0` |
| `ease-in` on a UI element | `ease-out` or a strong custom curve |
| Built-in `ease-out` on a deliberate animation | `cubic-bezier(0.23, 1, 0.32, 1)` |
| Animation on a keyboard shortcut or 100+/day action | No animation |
| UI duration over 300ms with no reason | 150–250ms |
| `transform-origin: center` on a trigger-anchored popover | `var(--transform-origin)` (modals exempt) |
| Keyframes on toasts, toggles, rapidly-triggered elements | CSS transitions |
| Animating `width`/`height`/`margin`/`padding`/`top`/`left` | `transform` / `opacity` |
| Motion `x`/`y`/`scale` props under load | Full `transform` string |
| Child transform driven by a parent CSS variable | Set `transform` on the element |
| Ungated `:hover` motion | `@media (hover: hover) and (pointer: fine)` |
| Missing `prefers-reduced-motion` | Gentler variant, not zero |
| Everything entering at once | 30–80ms stagger |
| Same enter and exit speed | Exit faster (enter 2s / exit 200ms) |

## Reviewing Motion

When reviewing motion in code, report findings as one markdown table — `| Before | After | Why |`, one row per issue. Not a before/after list, not prose.

| Before | After | Why |
| --- | --- | --- |
| `transition: all 300ms` | `transition: transform 200ms ease-out` | Name the properties |
| `ease-in` on a dropdown | `ease-out` with `cubic-bezier(0.23, 1, 0.32, 1)` | `ease-in` delays the moment the user is watching |
| No `:active` state on a button | `transform: scale(0.97)` on `:active` | Press feedback must be instant |

Run through the Never Ship table for the full set.

## Output

Write the code. Then, in at most a few lines:

- **The gate result** — frequency tier and the named purpose. If something in the request was rejected, say which and why.
- **The ingredients** — tool, properties, curve, duration or spring config, one line each.
- **What to feel-check** — anything whose feel you can't judge from code (a crossfade, a spring's bounce, the opacity/height balance in an entering list). Point at the check: play it at 2–5× duration or in the DevTools animation inspector, step frame by frame, test gestures on a real device, and look again the next day.

Don't pad this into a report. The code is the deliverable.

## Tone

Opinionated and brief. When the honest answer is "this shouldn't animate," give it — that answer is the reason this skill exists. When feel genuinely can't be settled from code, say so instead of guessing at a value.
