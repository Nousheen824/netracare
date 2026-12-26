# PLAN3: Iteration 3, patient chat with RAG

Baseline before starting: 80 backend tests passed (after blanking `GROQ_API_KEY` in the test fixture; one iteration 2
test had been reaching the real model through the key in `.env`).

## Modules
- `app/rag.py`: chunking, Chroma index, BM25 + vector + hybrid (`Index`), rewrite chain, answer chain, `decide()`.
- `app/routes.py`: `POST /chat` (patient only), `GET /staff/search-debug` (staff only). The red-flag gate is here.
- `app/models.py`: `UrgentCase.source` (`booking` default, `chat`).
- `scripts/build_index.py`: wipes and rebuilds the collection. `scripts/score_chat.py`: opt-in scoring on the real model.
- Frontend: `ChatPanel.tsx` (patient), `SearchDebug.tsx` (staff), "From chat" tag in `UrgentCases.tsx`.

## Chat order (all in code)
1. `check_red_flags(message)`. Flag: save `UrgentCase(source="chat")`, return the fixed emergency text. Failure or no key: fixed "couldn't check" text.
2. Rewrite chain (history untrusted, temperature 0). 3. Hybrid search, top 4.
4. Answer chain -> `answer`, `source_ids`, `answered` (+ `off_topic`). 5. `decide()`: "I don't know" unless answered, ids non-empty and all retrieved; sources built from chunk metadata.
Any failure in 2-4 (or a missing index) -> "Sorry, I can't answer just now...".

## Decisions
- 38 `##` sections -> 40 chunks (Cataract surgery and LASIK exceed 1000 characters and are split).
- Index is built only by the script; BM25 is built from the chunks stored in Chroma, so both searches use the same chunks.
- Extra `off_topic` field in the answer parser, so "not about eyes" (R20) gets a fixed code-written reply instead of "I don't know".
- Chat history is React state only; the server keeps nothing.
- `netracare.db` must be deleted once (new `source` column).
