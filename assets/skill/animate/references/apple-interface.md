# Apple Interface Craft

The parts of Apple's interface design that aren't motion: materials and depth, type, feedback across senses, the design principles they reason with, and what makes a component feel finished. From WWDC design talks (*Designing Fluid Interfaces*, *The Details of UI Typography*, *Principles of Great Design*, *Designing Audio-Haptic Experiences*), translated to the web platform.

The through-line: an interface feels alive when it behaves like the physical world — responds instantly, moves continuously, carries momentum, resists at boundaries, and can be redirected mid-motion. That part is in SKILL.md. Everything here is about what the surfaces, letters, and senses are made of.

Design serves four human needs: **safety/predictability, understanding, achievement, joy.** Every rule below serves one of them.

## Craft Posture

Good taste is not personal preference — it's a trained instinct: the ability to see beyond the obvious and recognize what elevates. Train it by surrounding yourself with great work, studying why something feels good, reverse-engineering animations, inspecting interactions.

Most details users never consciously notice, and that is the point: when a feature works exactly as someone assumes it should, they proceed without a second thought. "All those unseen details combine to produce something that's just stunning, like a thousand barely audible voices all singing in tune" (Paul Graham). Beauty is also leverage — people choose tools on the whole experience, not on the feature list.

## Spatial Consistency

> "If something disappears one way, we expect it to emerge from where it came."

- **Anchor interactions to their source.** A menu, popover, or sheet originates from the element that triggered it — `transform-origin` at the trigger, so the relationship between button and content is obvious.
- **Enter and exit along the same path.** In-from-right must dismiss to the right. In-from-right / out-the-bottom reads as disconnected.
- **Hint in the direction of the gesture.** People predict a final state from a trajectory; intermediate frames should telegraph where things are going (Control Center modules "grow up and out toward your finger"), not interpolate blindly.

## Materials & Depth

Translucency is a floating functional layer that brings structure without stealing focus. On the web, approximate it with `backdrop-filter`.

- **Build nav/toolbars/sheets as translucent layers** (`backdrop-filter: blur()` + semi-transparent background) with content scrolling underneath — not opaque bars that consume a fixed strip.
- **Material weight encodes hierarchy:** darker/heavier materials separate structural regions (sidebars); lighter materials draw attention to interactive elements. **Never stack a light translucent surface on another** — legibility collapses.
- **Bigger surfaces should read as thicker:** stronger blur + deeper shadow than small chips. Context-aware shadow: heavier over busy/text content, lighter over plain backgrounds.
- **Dim to focus, separate to keep flow.** A modal task pairs the surface with a dimming scrim and pushes the background back. A parallel, non-blocking panel uses translucency and offset *without* a scrim. Stacked sheets: progressively dim and push back each parent.
- **Vibrancy keeps text legible over changing backgrounds.** Over blurred surfaces don't use flat gray — higher contrast, slightly heavier weight, a small letter-spacing bump. Put color on a solid layer, not the translucent foreground.
- **Scroll edge effects, not hard dividers.** Instead of a 1px border under a sticky header, fade a small blur/gradient mask where content meets floating chrome — only where the UI actually overlaps content.
- **Materialize, don't just fade.** For glass/blur surfaces animate blur radius and scale together on enter/exit, so the surface reads as a material arriving.

```css
.toolbar {
  background: rgba(255, 255, 255, 0.6);
  backdrop-filter: blur(20px) saturate(180%);
  border-top: 1px solid rgba(255, 255, 255, 0.4); /* bright top edge = light catching the material */
}
```

## Typography

Type should change shape with size; the same discipline applies on the web.

- **Tracking is size-specific — never one value for all sizes.** Large display text wants *negative* tracking; small text wants slightly *positive* for legibility. Tighten headings, leave body near `0`.
- **Leading tracks size inversely.** Tight on large headings, looser on body. Increase for scripts with tall ascenders/descenders; tighten for dense information-heavy UI.
- **Build hierarchy from weight + size + leading as a set**, not size alone. Emphasize with weight — presence without taking more space.
- **Respect the user's text-size setting** (Dynamic Type). Space in `rem`/`em`, not fixed px, so larger text doesn't break the layout.
- **Default to the system font** before a custom face; it already ships optical sizing, tracking tables, and legibility tuning. Override only with a reason.

```css
:root { font: 100%/1.5 system-ui, sans-serif; }

.display {
  font-size: clamp(2rem, 5vw, 4rem);
  line-height: 1.05;        /* tight leading for large text */
  letter-spacing: -0.02em;  /* negative tracking as it grows */
  font-optical-sizing: auto;
}
```

## Multimodal Feedback

Three rules for combining motion, sound, and haptics:

1. **Causality** — it must be obvious what caused the feedback. Trigger it on the actual causal event (the toggle flipping, the item snapping home) and match its character to the action's physicality.
2. **Harmony** — visual, sound, and haptic fire on the **same frame**. Latency between them destroys the illusion; don't let a CSS transition lag the audio or the Vibration API.
3. **Utility** — feedback only where it earns its place. Reserve haptics/sound for success, error, commit, snap. Over-feedback trains users to ignore all of it.

## Reduced Motion, Contrast, Transparency

`prefers-reduced-motion` is covered in SKILL.md. Three more signals belong in the same component:

- **`prefers-reduced-transparency: reduce`** — make translucent surfaces frostier/solid: raise background opacity, drop the blur.
- **`prefers-contrast: more`** — near-solid backgrounds with a defined, contrasting border.
- **Vestibular safety** — avoid full-viewport moving backgrounds, slow looping oscillations (near 0.2 Hz / one cycle per 5s), and abrupt brightness jumps (ease dark↔light theme changes). Make large moving objects semi-transparent while they travel; fade big surfaces out during a large reposition and back in once settled.

```css
@media (prefers-reduced-transparency: reduce) {
  .toolbar { background: white; backdrop-filter: none; }
}
```

## The Eight Principles

The names to reason with when a design decision has no obvious right answer:

1. **Purpose.** Make with intention; decide what *not* to build. Every feature asks for the user's time, attention, and trust — spend that budget only where it pays off.
2. **Agency.** Keep people in control: offer choices, don't force a single path. Back it with forgiveness — easy undo for slips, a confirmation dialog only for genuinely destructive, irreversible actions (use sparingly; overusing it trains people to click through).
3. **Responsibility.** Act in the user's interest. Privacy: ask at the right moment, only for what's needed, transparently. Safety: anticipate misuse and harm — especially with AI (an allergy-aware recipe app must not suggest a harmful ingredient). Add previews, confirmations, disclaimers; cut a feature whose risk outweighs its value.
4. **Familiarity.** Build on what people already know. Metaphors neither too literal nor too abstract (a trash can means delete), and honor their physics. Things that look the same must behave the same and live in the same place so people can predict what happens next. Only break a familiar pattern if you can prove it's better — then test it.
5. **Flexibility.** Design for different contexts, devices, and the full range of abilities. Adapt to the platform (phone = quick touch; desktop = deep workflows with precise pointer control) and to the situation. Design inclusively (age, language, expertise, accessibility). When no single layout fits everyone, let people personalize.
6. **Simplicity — not minimalism.** Strip the unnecessary so the core purpose shines; burying everything in one place looks minimal but isn't simple. Be concise (plain language, fewer steps) and clear (hierarchy — order, spacing, contrast — so the most important thing is the most obvious). Every element earns its place; sometimes *adding* context simplifies (a scrubber that shows time remaining). Show the common path first, advanced options one level deeper.
7. **Craft.** Uncompromising attention to detail builds trust. Nothing is random — every spacing, timing, and alignment value is a deliberate choice you can defend. Jittery scroll, misaligned icons, and layouts that break on rotation read as carelessness. Craft needs iteration and longevity.
8. **Delight.** The result of getting the other seven right, not confetti tacked on top. Decide the emotion you want people to feel (calm, confident, excited) and reinforce it in every decision.

Tactical rules that serve them:

- **Feedback comes in four kinds:** status, completion, warning, error. Confirm meaningful actions, expose ongoing status, warn before problems, validate inline (not on submit).
- **Wayfinding.** Every screen answers: Where am I? Where can I go? What's there? How do I get out? Never trap the user.
- **Grouping & mapping.** Proximity implies relationship; place a control near what it affects and arrange controls to mirror what they change. If you need a label to explain a control, the mapping is weak.
- **Direct, specific labels beat safe generic ones.** Name nav items for their contents ("Progress", "Library"), not vague umbrellas ("Home").

## Component Craft

What separates a component people love from one that merely works (from building Sonner):

1. **Developer experience is the product.** No hooks, no context, no complex setup. Insert once, call from anywhere. The less friction to adopt, the more people use it.
2. **Good defaults matter more than options.** Ship beautiful out of the box; most users never customize. Default easing, timing, and visual design should be excellent.
3. **Naming creates identity.** A name with character beats a descriptive one when the product can carry it.
4. **Handle edge cases invisibly.** Pause timers when the tab is hidden, fill gaps between stacked toasts with pseudo-elements so hover still works, capture pointer events during drag. Users never notice — that's exactly right.
5. **Cohesion over correctness in isolation.** Pick motion values that match the component's personality: a playful component can be bouncier, a professional dashboard should be crisp and fast. Sonner reads as elegant partly because it's slightly slower than the generic UI budget and uses `ease` rather than `ease-out`. The animation matches the toast design, the page, the name.
6. **Ship a documentation site you can play with.** Interactive examples with ready-to-use snippets lower the barrier more than prose ever will.

Pairs that have no formula: opacity against height when list items enter and exit — adjust until it feels right, then check it again the next day.

## Process

- **Prototype interactively.** An interactive demo is worth a million static designs; playing with it is how you discover the interface, and a working prototype sets a bar that prevents a mediocre implementation.
- **Design interaction and visuals together.** You shouldn't be able to tell where one ends and the other begins. Motion is not a layer added after the pixels.
- **Test with real people in real context**, and review motion with fresh eyes — slow motion, frame by frame, next day.
