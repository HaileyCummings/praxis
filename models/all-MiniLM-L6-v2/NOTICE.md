# all-MiniLM-L6-v2 (quantised ONNX)

- Model: `sentence-transformers/all-MiniLM-L6-v2`, https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2
- License: Apache License 2.0, https://www.apache.org/licenses/LICENSE-2.0 (stated in the model card)
- Files here: `model_quint8_avx2.onnx` (the 8-bit quantised export published in the model repository, `onnx/model_quint8_avx2.onnx`) and `tokenizer.json`, both unmodified.
- Output: 384-dimension sentence vectors from mean pooling over the last hidden state, then L2 normalisation.
- SHA-256: `model_quint8_avx2.onnx` b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21; `tokenizer.json` be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037.
- Praxis made no changes to the weights. The quantised file differs slightly from the full-precision model; `docs/evidence/neural_fidelity.json` records by how much.
