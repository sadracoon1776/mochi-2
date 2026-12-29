# Offline wardrobe atlases

Original lavender remains the canonical default. Cozy everyday (sage knit cardigan,
cream jumper, lavender skirt) and elegant evening (wine gown and gloves) are optional
portrait packs. Each consists of eight endpoint poses and eight hand-reviewed
intermediate/idle poses. All artwork is bundled as compact alpha WebP data with
manually estimated facial landmarks. No network, model download or image processing
dependency is needed at runtime.

The wardrobe selector reloads the same local interface URL with an outfit query.
The served page chooses all portrait images and speech landmarks before the renderer
starts. Alternate tracks use a single unique intermediate and reverse back to the
selected resting image. Unused legacy cel slots are also replaced to prevent flashes
of the default clothing. Original outfit body interactions are unchanged; alternates
have measured face, ear and rose zones only, since their clothing and limbs differ.
The reload may end an in-progress animation or speech playback.
