"""Finland-local LLM backends (llama.cpp OpenAI-compat).

- ``QwenLocalBackend`` — claim-proposal text backend (manual-claims pipeline).

The producer-neutral adjudicator, vision, Docling, and Nemotron backends live in
``lawvm.ingest.llm_backends``.  Keeping only the FI manual-claims backend here
prevents a jurisdiction package from becoming a second owner of neutral ingest
machinery.
"""
