# Local model evaluation

One run on an RTX 3050 laptop with 4 GB VRAM. Each model received the same 50 text cases with a structured response schema, a 2,048-token context configuration and up to one prior agent message. Warm-up is excluded. No speech or booking operations were tested.

| Model | Intent | Intent and value | Wrong action proposals | Median | p95 |
| --- | --- | --- | --- | --- | --- |
| Qwen 2.5 3B | 24/50 | 11/50 | 13 | 0.51 s | 0.71 s |
| Qwen 3 4B | 34/50 | 23/50 | 8 | 1.21 s | 1.89 s |

Exact scoring also required an empty value when specified. The wrong action flag counts incorrect book, move and cancel labels. It misses incorrect times under a correct intent. Both models proposed cancellation when a customer asked for a price and explicitly prohibited cancellation. These were classification outputs only.

Qwen 2.5 remains a low-latency fallback. The application uses a narrower prompt than the benchmark and checks calendar availability and confirmation independently. These percentages describe model outputs, not final application accuracy.

The original benchmark script is included for reproducibility. Its candidate list includes untested alternatives. Only the two rows above were evaluated. There is no need to run it to use the app.
