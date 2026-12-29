# MOCHI's local portrait animation stack

The original canonical HTML, resting image, five intact reaction endpoint drawings, and twelve archived close-up emotion illustrations are preserved. The local launcher serves the same HTML with twenty new ImageGen-assisted artwork cels derived from the owner's original reference images. The two defective thinking and dreamy endpoints are repaired in the served UI without overwriting their original art. Each source sheet and each normalized crop was visually inspected for dress continuity, facial identity, glove anatomy, scale, opacity and alignment. The original art remains the visual standard.

- Sixteen entry/return cels: two each for joyful, curious, bashful, playful and serene, three each for thinking and dreamy.
- Two resting idle cels: gentle tilt and blink.
- Two fully clothed, repaired endpoint cels.

Artwork is normalized to a common 307×621 canvas and bottom anchor, bundled locally as WebP image bytes in updater-compatible JSON. Intermediate and repaired frames have their own measured approximate mouth, eye, neck and ear landmarks. The local renderer reuses the existing motion and real audio lip clocks, plays the drawn transitions forward, holds the selected pose, returns through reverse cels to the exact original rest, and routes interruptions through rest. It uses existing WebGL and still-image modes; reduced-motion users get immediate stable poses. Body touch hitboxes are mapped at endpoints; transitional frames intentionally do not offer approximate touch hitboxes. The twelve close-up emotion drawings remain reference archives, and all semantic emotion profiles still select a body-pose track with their existing expression/timing effects.

This is hand-authored playback and raster artwork, not neural animation or full skeletal interpolation. New frames retain the character but some minor linework and proportions vary across generated cels. The direct standalone original HTML remains unchanged; launch MOCHI to use the locally enhanced served interface.


The optional animated cherry tree uses a single local transparent illustration and a lightweight CSS sway rooted at the lower-left. It remains behind the character and both petal layers, is user-toggleable in Appearance settings, and respects reduced-motion preferences without a new rendering loop or GIF decoder.
