# Yapper 1.3.13

- Raise sherpa-onnx to 2.0.3+ and Moonshine Voice to 0.1.6+ (speculative decoding and Windows hybrid-CPU streaming fixes).
- Offer Parakeet Ultra (same footprint as v3) and Redux (smaller CPU pack) beside v3/v2.
- Add Cohere Transcribe (~2B INT8, ~2.5 GB) as a high-accuracy ONNX engine with an explicit language setting.
- Bias Moonshine live preview with dictionary keyterms when recognition hints are enabled.

Validation: Python warm-up and keyterm unit tests; frontend typecheck. Full model downloads and GPU/CPU timing still need desktop hardware checks.
