# Flow: a store assistant that answers from words and photos

**NACK Inc.:** Nguyen Tran, Cecilia Hua, Aditya (Adi) Singh, Kevin Long

ADSP 32027, Generative AI: Principles and Applications, University of Chicago. Final project.

**Live site:** https://nguyennhattran.com/flow/ · **Code:** https://github.com/NguyenTran2002/ask-nack-shop. Design decisions are cited as F-numbers from its decision log (`ARCHITECTURE.md`, Section 13).

## 1. Problem and what we built

Shoppers ask about products in words and in pictures. An assistant that reads both can answer faster and more accurately, leaving fewer questions for human agents. The course brief asks for one over the Amazon Product Dataset 2020, built from multimodal retrieval, an open-source language model and a user interface.

We built **Flow**, a fictional online store, and **NACK**, its assistant. A shopper types a question or adds a photo. NACK searches the store's catalogs, reads the listings and answers with a card for each product it recommends. Before the answer is shown, code checks every cited product and every price. **Partners** lets NACK search other merchants live; **Checkout** has NACK fill a cart from the conversation. The order is simulated: no payment, address or shipping details are taken.

The store has two catalogs. The project catalog is the 2020 dataset in full, always searched first. None of the brief's example products (KitchenAid, AirPods, Echo Dot, Fitbit, Galaxy S21, Nest Mini) is in it, so we added an extended range of 75,000 products from the Amazon Reviews 2023 metadata, searched only after the project catalog (F3). Flow never presents itself as Amazon: category levels that name Amazon are renamed or dropped (F41), and catalog products never link out.

![Figure 1. Flow on the live site. (a) A photo question: NACK says what the photo shows, offers the closest products the store carries, and cites each as a card. (b) A product's detail view, the one place that names its source catalog.](figures/flow-app.png)

We worked in four seats, each with its own code folders, contracts and tests (Appendix A). One rule decided every trade-off: quality first, then cost, then speed (F16).

## 2. Data: understanding and preparation

### 2.1 The 2020 project catalog

We pinned a Parquet conversion of the Kaggle dataset by its hash and never modified it. It has 10,002 rows and 10,001 unique products; two thirds are Toys & Games. The conversion drops the original's 13 empty columns, brand among them. Cleaning is mechanical only, driven by a measured quirks report:

- **Prices** come in many forms: 9,510 single prices, 229 ranges (6 of them ending at a $9,999.99 placeholder), 94 printed twice, and 3 sale prices followed by a list price and page CSS. For those 6 we keep the low end; otherwise a $6.99 hockey stick would match "over $100" filters. 9,838 products (98.4%) get a typed price.
- **Age** hides in the spec text with its spaces removed, in 7 forms ("36months-15years"). We parse it into months for 5,960 products; 11 contradictory values ("18-8years") stay empty, raw text kept.
- **Boilerplate** is removed: "Make sure this fits by entering your model number" opens 7,357 About fields, and return-policy lines fill thousands of descriptions.
- **Photos:** a 1 × 1 placeholder pixel ends 9,776 image lists, and a "No image available" picture stands in for the photo of 12 listings. After 27 dead links, 9,962 products have a usable main photo.

### 2.2 The 2023 extended range

A fixed rule chose the 75,000 products once: physical goods only; a title, photo and price required; nothing already in the 2020 catalog; ranked by rating count within each department, with quotas proportional to each department's products with 1,000 or more ratings, capped at 15% and floored at 500 (F19). Table 1 compares the two catalogs.

**Table 1.** The two catalogs after cleaning.

| | Project catalog (2020) | Extended range (2023) |
|---|---|---|
| Source | Amazon Product Dataset 2020 (Kaggle), all of it | Amazon Reviews 2023 item metadata, selected |
| Products | 10,001 | 75,000, from 23 departments |
| Searched | Always first | Only after the project catalog |
| Category path | 91.7% | 100% |
| Typed price | 98.4% | 100% |
| Age stated | 59.6% | 5.7% |
| Brand | none (column absent) | 99.4% |
| Rating and count | none | 100% |
| Description | 87.6% | 46.7% |
| Usable main photo and model-judged color | 9,962 | 74,991 |

### 2.3 Color: the one attribute a model adds

Neither dataset has a color field, and color is what a photo shows most reliably (F6). Gemma 4 26B-A4B, an open-weights mixture-of-experts model running on our own GPU machine, read each main photo and returned a primary and an optional secondary color from a fixed list of 16, or "can't tell", as strict JSON. It labelled 84,953 products at about 0.55 seconds each; every answer was valid JSON. On 40 products checked against two blind references that agree with each other on 92.5% of primary colors, it agreed on about 60% with thinking off and 70–75% with thinking on. Thinking on takes 3.1 s per product, about 73 hours for both catalogs, so we ran it off (F28). These figures are model-checked, not human-verified, and the store labels every color "judged by a model from the photo".

### 2.4 The optimal combination of attributes

The brief's first task is to define the best combination of product attributes for a description. One shared function renders each product as a document of labelled fields, the text we embed for search. We compared ten field sets (nine planned, one designed after scoring), from the title alone to all nine fields (title, category, about, description, specs, price, age, brand, color). Each set's documents were embedded alone at 512 dimensions and searched with 600 text queries written from 2020 product photos, plus 2,000 photo queries as a check, under a decision rule fixed before scoring.

By the rule, all nine fields won (the tenth set tied it): Recall@10 0.942 against 0.890 for the earlier default of title, category and about, every paired 95% interval above zero (photo queries: 0.946 against 0.915). Description and color each helped; specs, price and age added nothing these queries could measure, since queries written from photos rarely name a model number. A model that knew the variants wrote the queries, and the color gain is partly circular, so the comparison, not the absolute values, is the result (F46).

## 3. Retrieval

The brief names CLIP as the encoder. We use Voyage's `voyage-multimodal-3.5`, which embeds text and photos in one space, and kept OpenAI's CLIP ViT-B/32 as the measured baseline (F9). Each product has two vectors, its document and its main photo, at 512 dimensions stored as 8-bit integers. A product scores its better match against the query, and words plus a photo add their scores. Filters on catalog, category, price, color, age and rating run inside the vector search.

The brief's vector database, Google Vertex AI Vector Search, is an example. We used MongoDB Atlas Vector Search on two free clusters, one per catalog: free, and in the same region as our services (F10). The free tier set the dimension: at 1,024 dimensions the 2023 data alone would be 382 MB, over our 350 MB budget per cluster; at 512 it is 306 MB (F47).

We measured on the 2020 catalog (Table 2). Photo queries are 916 held-out photos, each a different photo of a catalog product than its main photo (83 byte-identical duplicates set aside). Text queries are 876 short descriptions a vision model wrote from those photos, as a shopper might type them. Recall uses exact cosine over the whole catalog; Atlas, with 8-bit vectors and approximate search, returned the same Recall@1, @5 and @10 and an MRR within 0.001.

**Table 2.** Retrieval on the 2020 catalog (10,001 products), document and photo vectors together. Measured exactly; 95% intervals are in the source report.

| Queries | Encoder | Recall@1 | Recall@5 | Recall@10 | MRR |
|---|---|---|---|---|---|
| Photo (916) | CLIP ViT-B/32 | 0.436 | 0.572 | 0.617 | 0.499 |
| Photo (916) | Voyage, 512 dims | 0.702 | 0.825 | 0.864 | 0.761 |
| Text (876) | CLIP ViT-B/32 | 0.305 | 0.452 | 0.518 | 0.378 |
| Text (876) | Voyage, 512 dims | 0.557 | 0.763 | 0.813 | 0.651 |

Voyage leads CLIP by 25 to 27 points at Recall@1 for both kinds of query, and the intervals do not touch. 1,024 dimensions were never better than 512 by more than a point at Recall@1 or @10, so we kept 512. Many photo misses are held-out photos that do not show the product: size charts, notices, logos. These runs used the earlier three-field documents.

## 4. The assistant

![Figure 2. System architecture. Offline: cleaning, the color pass and the index builds. At run time: the web app streams each turn from a stateless API; the first read and the security screen run before the agent; the agent calls typed tools over Atlas; code checks the answer; the partner subagent runs only after the shopper presses Partners.](figures/architecture.svg)

### 4.1 Model and tools

The brief suggests an open-source model such as Llama 3.1 or Mixtral. We wanted one model that reads the shopper's photo and calls tools, so NACK runs on Qwen 4 35B-A3B, an open-weights model with 3B active parameters. We call the model through OpenRouter, routed only to zero-data-retention endpoints at fp8 or bf16 precision (F8, F66), rather than serving them ourselves.

Each turn is an agent loop of at most 20 steps and 240 seconds (F86). The model calls ten fixed, typed tools and never runs SQL or code (F11): `search`, `facets` (counts by category, color, brand or price band), `get_products` (full listings), `price_stats`, `calculate`, `convert_units`, three cart tools, and `ask_partners`, offered only after the shopper presses Partners. Code enforces the order: the 2023 range is searched only after the project catalog, in an earlier step. When a filtered search comes back empty, code retries it once without each filter and tells the model which one it dropped (F74).

### 4.2 Facts checked in code

Prices, specs and product facts come only from records. Before an answer reaches the shopper, code checks that every cited product came from this conversation's tool results, and that every price or computed number matches a record or a tool result. A failure earns one repair round; a figure that still fails is shown with a dotted underline and a note that Flow couldn't check it (F51). Arithmetic goes through `calculate`. For "is this a good price?", one model call labels which listings are the same product as the target (new, used, bundle, accessory and so on); code computes the lowest, median and highest price, refuses with fewer than three matches, and never mixes new with used (F13).

### 4.3 Photos stay in the conversation

The shopper's photo goes to the model as an image on every step of the turn, and later turns re-send it; a request keeps at most 30 images, and the shopper's photos are the last to be dropped (F77, F78). After each search the model also sees the hits' listing photos, so it can compare by eye; a photo is evidence for how something looks, never for specs or fit (F61). We did not replace the photo with a text description: a description loses detail, fixes the first guess, and leaves nothing that can look again.

### 4.4 The first read and the security screen

A classroom photo test checked whether an assistant claims more than a photo shows; our rerun found that NACK did so in about 6 of 41 answers, so we added the first read below, after which about 3 of 48 answers did (F96).

Before the main agent runs, two short forced-JSON calls run in parallel on the same model. The grounding intake classifies the photo (a product, several, not a product, unclear, none), lists what is visible and whether any text is readable, names the generic kind of product, and notes what the input cannot settle; its note closes the agent's system prompt, to be checked against the photo. The security screen judges whether the message, or text inside its photo, tries to override instructions, reveal the prompt, assign a persona or change prices. An attack stops the chat, enforced by a signed, locked conversation state (F97). Both calls fail open and add a median of about 1.0 second.

### 4.5 Prompting: zero-, few- and multi-shot

Our rule was few-shot by default for fixed-format tasks, but an example set stays only if it beats its zero-shot version in a measured comparison, with examples never taken from the evaluation questions. Zero-shot held in all three comparisons:

- **Color pass:** 67.5% primary-color agreement without examples against 62.5% with them, on 40 products.
- **Comparables judge:** 1,091 of 1,105 labels acceptable (98.7%) against 1,073 of 1,098 (97.7%) with worked examples, on 31 cases run 5 times each; the examples also cost 21 listings from price statistics, against 1. Model-checked (F43).
- **Partner report format:** 1 of 30 runs passed every check against 2 of 30 with examples, short of the pre-registered gap of 3; with examples, 12 of 30 final replies put prose before the required JSON, against 4 of 25 (F48).

The main agent's prompt is a zero-shot written procedure by design: example answers anchor its voice and can leak example products into real answers (F14). We did not measure a few-shot main agent, and no task used multi-shot prompting.

### 4.6 Partner search and checkout

The Partners button starts a subagent with three tools. `search_catalog` and `get_product` query Shopify's Global Catalog over MCP. Our own `compare_offers` converts offers to US dollars at Frankfurter reference rates, for comparison only, with the merchant's own price shown first (F37); the comparables judge keeps like-for-like offers, and code computes the statistics. Code rejects a query that carries buyer or location details, and the buyer's IP address and location are never sent. A run is bounded at 16 model steps, 30 catalog calls and 150 seconds (F84). Its report is signed by the server, and every partner price in an answer must match it. At Checkout the agent fills the cart with its cart tools; code prices each line from a record or the signed report and computes the total (F31).

## 5. Interface and deployment

The brief names Streamlit. We built our own web app (React 19, Vite, TypeScript) by choice, because streaming steps, a slide-over partner sheet and offline replays go beyond what Streamlit offers. Each agent step streams in as it happens, drawn with the products it found. Partner offers and the cart slide over from the right while the conversation continues. Every product opens a detail view, the one place that names its source catalog and model-judged colors (F67). A scripted demo replays recorded turns with no API calls, a fallback if a model provider fails (F40). The app still does the brief's two interface tasks: questions by text or photo, and responses in a user-friendly form.

The API is FastAPI with server-sent events, and stateless: each turn the browser sends the history and a server-signed state token holding the partner flag, partner reports, the cart and earlier tool results (F77). Uploaded photos are size-limited, normalized to a JPEG of at most 1,024 pixels, and never stored.

Both services run on Google Cloud Run, built from a clean commit and tagged with it, with at most one instance so the per-IP rate limits are exact (F33). Spend caps summed from a cost ledger ($5 a day, $10 a week, $15 a month) and per-IP limits (20 requests a minute up to 600 a day) bound what the public site can spend. The deployed code is commit `6e2a4ca`.

## 6. Evaluation

Retrieval (Table 2), the field study, and the citation, price and latency figures below are measured exactly by code. Relevance, groundedness and correctness are model-judged.

**End-to-end answers.** The set has 45 questions, each one chat turn through the real agent, both catalogs and the production routing: 29 drawn from the catalogs with a fixed seed and 16 written by hand. They cover facts, finding by description, comparisons, price questions, arithmetic, products we don't carry, the brief's example products (asked by name) and photos. Code fixed the gold products and facts from the records before any paid call. The judge, Claude Haiku 5.5 at effort xhigh, is from a different model family than the agent. It reads the question, the answer, every tool output the agent read, the gold records and up to four listing photos, and reasons before each verdict.

**Table 3.** End-to-end answers from the final agent (with the first read), one run per question, partners off. Judge: Claude Haiku 5.5 at effort xhigh.

| Measure | Result |
|---|---|
| Code version | `3e7a351` |
| Answers | 44, plus 1 stopped by the security screen |
| Relevant (judged) | 44/44 |
| Correct against gold (judged) | 42/44 (2 partial, 0 wrong) |
| Grounded (judged) | 33/44 |
| All three (judged) | 32/44 |
| Gold product retrieved (code) | 38/38 |
| Gold product cited (code) | 38/38 |
| Every price exact (code) | 42/44 |
| Gold price stated when asked (code) | 15/15 |
| Median latency (measured) | 6.0 s |
| Mean model cost per answer (measured) | $0.0016 |

Groundedness is the weak spot. The judge's misses are small additions no record states, such as "one-piece plastic stool" or "the newest of the three". We set our quality bar at the brief's measures, relevance and accurate answers, and report groundedness as a diagnostic (F50). In earlier tuning runs, two nearly identical prompts swung groundedness by 5 to 7 of 36 answers, so one run measures it only roughly.

The stopped question was a false alarm: a toy car whose photo shows printed character names. After a fix (product text is never an attack), all 6 photo questions passed all three criteria. The deployed commit `6e2a4ca` hardened the first read further and was not re-run on the 45 questions; its guard, tried on its own, locked 0 of 165 harmless messages and stopped 24 of 24 attacks, including instructions written inside a photo.

**Partner decisions.** In scripted probes on the fixture catalogs (an earlier version of the prompt), with partners on, the agent called the partner search exactly when the shopper asked for partners or other stores, in 42 of 42 turns. With partners off, its suggestion of the Partners button followed the prompt's rules in 51 of 58.

## 7. Challenges and what we did about them

- **The brief's products were not in the data.** The 2023 range, chosen by a fixed rule, has listings for all of them but the Nest Mini (the Galaxy S21 only as the S21 Ultra), and the evaluation asks about all six.
- **Free-tier storage.** The first 2023 layout came to 446 MB at 512 dimensions against a 350 MB budget. Not storing the rendered document beside the record, encoding category prefixes as numbers and dropping two duplicate fields brought it to 306 MB.
- **A small model drops rules in a long prompt.** The agent's prompt is about 50,000 characters. A prompt pass that added rules against the judged failures left groundedness at 18 of 36 before and after. We moved what code can check into code (citations, prices, arithmetic, search order, widening an empty search) and gave photo grounding its own short call.
- **A judge that rejected its own target.** The comparables judge's first prompt labelled the target listing itself "unclear" in 49 of 94 calls, so every price comparison lost a listing. A target rule and two more rounds fixed it (F43).
- **Partner runs that showed unrelated listings.** In 3 of 3 early runs the subagent's final JSON failed validation, and the fallback showed every listing it had seen, 20 to 50 groups. Putting the selection first in the schema, one repair turn, and a fallback limited to products read in detail gave 6 of 6 valid replies (F83). A filter that keeps prices and counts code-written had replaced the model's summary in 50 of 55 replies; a narrower filter plus one targeted rewrite let it through in 14 of 15 live replies (F91, F92).
- **Missing fields read as "no".** 94% of the 2023 range states no age, so an age filter dropped nearly all of it. An age filter now keeps products that state no age, and the answer says so (F73).

## 8. Limitations and future work

- **Groundedness.** 33 of 44 answers were fully grounded. A call that reviews the draft would catch additions however they are worded; with the agent's own model it caught 3 to 5 of 7 bad photo answers in a small test, so it waits for a stronger reviewer model.
- **Photos.** NACK offers the closest product the store carries, not a confirmed match, and a small share of photo answers still claim more than the photo shows. Four of the six photo questions use the catalog's own main photo, an easy case by design; real shopper photos were not measured. The judge never sees the shopper's photo, only listing photos.
- **Retrieval evidence** covers the 2020 catalog only, with queries a model wrote from photos: not the 2023 range, real shopper wording, or queries mixing a photo and words. Ranking uses vectors only (the keyword index serves facet counts), so exact model numbers rely on the embedding.
- **One judge, one run.** Each question ran once. We did not re-grade Flow's answers with a stronger judge or by hand; the choice of Haiku 5.5 rests on our midterm project, where a stronger model graded it blind and agreed on all 56 answers checked. Color and comparables labels are model-checked.
- **Partner search** was tested on small live samples; a run may take up to 150 seconds, though the longest partner turn we measured took 26.1 s.
- **The security screen** is untested on disguised attacks (encoded text, other languages, attacks spread over several messages), and its lock binds only a client that keeps the signed state.
- **Next:** a faster partner search; colors checked by people, and a thinking-on color run; a reviewer on a stronger model; keyword ranking for model numbers.

---

## Appendix A. Team, contributions and AI-tool disclosure

### Team and contributions

| Member | Seat | Owned |
|---|---|---|
| Nguyen Tran | Lead: Agent and Platform | The setup phase (contracts, fixtures, acceptance tests), the color pass, the main agent and its checks, `calculate` and `convert_units`, the API, the cost ledger, the web UI, deployment, the end-to-end evaluation |
| Cecilia Hua | Catalogs | The 2020 quirks report and cleaning, records for both catalogs, the shared document builder, data-quality counts |
| Aditya (Adi) Singh | Retrieval | The photo download run, embeddings, index builds on both clusters, the retrieval layer, Recall@k with the CLIP baseline, the dimension and storage layout |
| Kevin Long | Prices and Partners | Shopify Global Catalog exploration and client, the partner subagent and its records, the comparables judge, `price_stats`, the currency conversion |

### AI-tool disclosure

- **This write-up:** assisted with Claude Opus 5.5, which drafted it from the repository's reports, decision log and result files. Every number was checked against those files.
- **Code:** written with help from Claude Code. Commit trailers record Claude Opus 5.5 on 145 commits and Claude Sonnet 5.5 on 25, of 190 commits (as of `7a292c8`).
- **Evaluation helpers:** Claude Opus 5.5 wrote the field study's 600 text queries (Section 2.4). Claude sessions checked the color and comparables labels; those results are reported as model-checked.
- **Images:** OpenAI's `gpt-image-2.6-sunburst` generated all four example shopper photos on the start page (`web/public/examples/`; prompts in `web/scripts/example_photos.json`, script `web/scripts/example_photos.py`).

**Table A1.** Models the system and its evaluations use, and where each is set.

| Model | Used for | Where it is set |
|---|---|---|
| `qwen/qwen4-35b-a3b` (Qwen 4 35B-A3B, open weights), through OpenRouter | Main agent; first read and security screen; comparables judge; partner subagent; the retrieval evaluation's text queries | `agent_model` in `src/nackshop/config.py`; provider order in the same file |
| `voyage-multimodal-3.5` (Voyage AI) | Document, photo and query embeddings | `MODEL` in `src/nackshop/retrieval/embedder.py` |
| `gemma-4-26b` (Gemma 4 26B-A4B, Google's `gemma-4-26B-A4B-it`, open weights, local) | Color pass, offline | `DEFAULT_MODEL` in `src/nackshop/enrichment/colors.py`; stamped on every row of `manifests/colors-*.jsonl` |
| CLIP ViT-B/32 (OpenAI weights, local) | Retrieval baseline only | `reports/retrieval/scripts/embed_clip.py` |
| `claude-haiku-5-5` (Anthropic API) | End-to-end answer judge only | `JUDGE_MODEL` in `reports/agent/e2e_eval.py` |
| `anthropic/claude-haiku-5.5` (OpenRouter) | Judge for three checks in the partner report-format evaluation | `reports/partners/report_format_eval.py` |

## Appendix B. References

From the course brief:

1. Radford, A., et al. "Learning Transferable Visual Models From Natural Language Supervision." ICML 2021. (CLIP; our retrieval baseline.)
2. Liu, Z., Wang, Y., et al. "Vision-Language Alignment and Variance Adjustment." ICCV 2023. (Cited in the brief; not used in our system.)
3. Lewis, P., et al. "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks." NeurIPS 2020.
4. Li, X., et al. "Pre-trained Vision and Language Transformer for Multimodal Understanding and Generation." IEEE TPAMI 2022. (Cited in the brief; not used in our system.)

Data, models and services we used:

5. PromptCloud. "Amazon Product Dataset 2020." Kaggle. We used a Parquet conversion on Hugging Face (`calmgoose/amazon-product-data-2020`), pinned by commit and hash.
6. Hou, Y., et al. "Bridging Language and Items for Retrieval and Recommendation." 2024. (Amazon Reviews 2023; `McAuley-Lab/Amazon-Reviews-2023` on Hugging Face, item metadata.)
7. Voyage AI. `voyage-multimodal-3.5` documentation.
8. Qwen Team. Qwen 4 35B-A3B model card.
9. Google DeepMind. Gemma 4 model card (`gemma-4-26B-A4B-it`).
10. Anthropic. Claude Haiku 5.5 and the Messages API documentation.
11. OpenRouter. API documentation: provider routing and zero data retention.
12. MongoDB. Atlas Vector Search and Atlas Search documentation.
13. Shopify. Global Catalog, accessed over the Model Context Protocol (MCP).
14. Frankfurter. Currency exchange rates API (reference rates).

## Appendix C. How to reproduce

- **Start:** `README.md`, then `make help`, which lists every command (tests, local Atlas, index builds, a terminal chat with `make ask`, the API and the web UI).
- **Design:** `ARCHITECTURE.md`: the system, the data rules and the decision log (F1 to F100).
- **Data:** `make raw-2020` fetches the pinned 2020 file and checks its hash. The 2023 raw records stay private to the team (F99), but the product list is in `manifests/extended-2023.csv`.
- **Reports and their scripts:** `reports/catalogs/` (quirks, data quality, field study), `reports/retrieval/` (Recall@k, storage), `reports/partners/` (judge labels, partner probes, report format), `reports/agent/` (the end-to-end evaluation, `e2e_eval.py`, and every result file used in Table 3).
- **Deployment:** `docs/deploy.md`.
