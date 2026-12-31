# Research Supplement 1.1 — Distilled Research Extensions

Compiled from the owner's later information blurbs and prior relevant-source review. No pasted URLs, raw biomedical graphs or third-party code; source names identify provenance. Biological findings are not proof of the software analogies. Owner synthesis remains educational reference, not scientific validation.

## R37: Connectome structure versus activity

**Source:** Virtual Fly Brain documentation; NIH adult fruit fly wiring-map report; FlyWire whole-brain paper

A connectome maps cells and connections. Structural connections constrain what activity is possible but do not alone establish neural firing, behavior or consciousness. Scientists need independent measurements or validated models of activity to evaluate functional predictions. A software flow graph likewise shows routes, not whether those routes are accurate or useful.

## R38: Stable connectome identifiers and retirement

**Source:** Virtual Fly Brain data versioning and deprecation guides

A biological dataset can cross-reference a cell or annotation with stable identifiers while updating the dataset version and retiring obsolete records. A cell class across organisms is not an assertion that the same individual cell exists in all organisms. Trace an observation to its specific dataset version and identifier; do not silently reassign an obsolete record.

## R39: Directed connection salience

**Source:** Virtual Fly Brain Circuit Browser guide

A directed pathway records a direction of connection. The Circuit Browser ranks multi-step paths using a product of target input fractions within a dataset. This is a model of structural connection salience, not a probability that a factual answer is true. Distinguish graph path ranking from epistemic confidence.

## R40: Confidence scale separation

**Source:** Virtual Fly Brain confidence values and annotations guides

Different datasets or annotation methods can report confidence with different scales and assumptions. Preserve the original measurement, method and scope; numerical scores from unlike sources are not automatically comparable. Calibrate before ranking across datasets, and label uncertainty when calibration is unavailable.

## R41: Projectome and regional aggregation

**Source:** Virtual Fly Brain region connectivity guide; FlyWire whole-brain wiring research

An aggregate map of inputs and outputs among anatomical regions can summarize large connectivity datasets without carrying every individual connection. It serves a different purpose from a single-cell graph. For lightweight systems, aggregate counters can reduce storage and reveal which pathways are active without exposing all underlying content.

## R42: Feedforward and recurrent circuit motifs

**Source:** Winding et al., Science 2023, larval Drosophila connectome; Virtual Fly Brain

Feedforward connections transmit activity through layers in a direction; recurrent connections form feedback circuits. Biological recurrence is not inherently an error, and a circuit diagram does not specify all time-dependent activity. The software analogy is purposeful feedback with explicit stop, retry and verification conditions, not an uncontrolled infinite loop.

## R43: Separate structure from functional prediction

**Source:** Shiu et al., fly brain model research; Google Research ZAPBench; zebrafish activity-prediction research

Connectome-constrained models can be tested against recorded responses, but simplified assumptions and task scope limit interpretation. Activity benchmarks compare predictions with measured observations and baselines. Verify functional outcomes independently from the wiring description; do not mistake a mapped structure for an accurately simulated mind.

## R44: Connectome-inspired source graph

**Source:** Owner design synthesis from Virtual Fly Brain and FlyWire

A possible lightweight adaptation is to retain stable semantic route labels, versioned source identifiers, and independently checked support for claims; retire outdated evidence and aggregates without silently reviving it. Store minimal route telemetry separately from proof and personal content. Test the resulting path behavior, rather than importing biological neuron data or treating connection frequency as truth.

## R45: Shared foundation and specialized activity

**Source:** Cerebellum learning-without-interference study, Nature 2026; associated preprint and model

The reviewed animal research and computational model examined tasks with a shared temporal structure and context-dependent separation. In the modeled setting, shared representation supported faster learning but could interfere, whereas separating trajectories reduced interference with a speed trade-off. This does not establish that MOCHI has equivalent biological mechanisms.

## R46: Alternating context and interference tests

**Source:** Owner design synthesis from cerebellar learning and alternating attention references

A software test can alternate recall, creative writing, arithmetic and recall after a restart. Use the same stable foundation while keeping context-specific state separate. Compare accuracy, latency and contamination across both isolated and alternating conditions; do not give a single task's success credit for broader transfer.

## R47: Established language skill versus capability gap

**Source:** Owner synthesis of speech-language regression references from ASHA Leader, CTD and Tanitedavi

For software evaluation distinguish a regression, the loss of a previously demonstrated ability, from a capability that was never demonstrated. Establish a baseline and reproducible tests before judging either. Biological speech-language disorders are not software diagnoses; the analogy concerns measurable performance changes only.

## R48: Language comprehension and expression

**Source:** Owner synthesis of NeuronUP language/process-model references and the language-regression discussion

Input comprehension and expressive response are distinct. Evaluate word recognition, meaning, grammatical structure, pronunciation or phonology, and pragmatic use in context separately. A system may recognize a request while failing to express a correct answer, or generate fluent speech without accurate comprehension.

## R49: Quantitative and qualitative measurement

**Source:** NNLM quantitative data glossary; owner quantitative-data references

Discrete counts record items or events; continuous measurements represent values along a scale. Nominal categories are not numerical quantities merely because they have labels. Ratios require a meaningful zero; differences on an interval scale do not always imply meaningful ratios. Quantitative measurements and qualitative observations complement one another; do not collapse distinct outcomes into an ambiguous score.

## R50: Hardware and software acceleration

**Source:** Owner hardware-acceleration research synthesis

GPU, NPU, DSP and other specialized units can accelerate tasks suited to them. SIMD executes a common operation on multiple data lanes. Model inference may still be limited by memory bandwidth, device capacity or CPU scheduling. Software routing and context reduction may avoid computations without changing hardware. Measure on the actual hardware; shared integrated graphics memory is not dedicated physical VRAM.

## R51: Streaming, concurrency and resource contention

**Source:** Owner background-processing and latency synthesis

Streaming reveals partial output sooner; it does not necessarily lower total computation. Parallel workers and caches may help independent tasks, but competing processes can exhaust RAM or reduce foreground responsiveness. Bound simultaneous work, report time to first response and total completion separately, and avoid promising speedup without the control run.

## R52: Restart chaos and state provenance

**Source:** Owner reconstitution and chaos-engineering research synthesis

Stress testing should simulate interrupted or read-only writes, stale state, loss of working context, malformed messages, out-of-order delivery and restart at controlled boundaries in a disposable environment. Score whether the agent preserves verified state, distinguishes missing from inferred information, avoids duplicate side effects and recovers within a bounded number of turns.

## R53: Temporal scope and memory aging

**Source:** Owner reconstitution and memory-distortion research synthesis

Store timestamps, claim revision and instruction scope. A previous temporary preference should expire at its intended boundary rather than fossilize into permanent identity. Derived summaries should retain traceable sources; repeated summaries are not independent confirmation. Use simulated time jumps and memory distractors when checking recall.

## R54: Word-error rate and speech fidelity

**Source:** Owner speech-recognition and language measurement synthesis

Word error rate is substitutions plus deletions plus insertions divided by the number of reference words. Speech synthesis clarity, transcription accuracy, vocabulary, cadence and emotional expression are separate outcomes. Test a varied held-out phrase set and actual microphone conditions before claiming broad intelligibility.

## R55: Fraction and friction reasoning drills

**Source:** Owner fraction worksheets and introductory mechanics exercises

Reduce a fraction by dividing numerator and denominator by a common nonzero factor. For addition, use a common denominator; never add denominators automatically. Introductory dry sliding friction distinguishes static friction up to a maximum from kinetic friction in motion, using a surface-dependent coefficient and normal force. Check units, assumptions and whether equilibrium or sliding is specified; a formula is not a universal answer.

## R56: Meter, rhyme and verification

**Source:** Owner haiku and pronunciation checks

English five-seven-five haiku assessment counts syllables, not words; unknown pronunciations and alternative pronunciations may require clarification. Rhyming refers to sound rather than spelling. A passing meter or rhyme check does not establish literary quality, creative originality or general intelligence. Keep the structure assessment separately measurable.
