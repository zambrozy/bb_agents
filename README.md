# bb_agents
bridge bidding agents

Python 3.14 project (managed with `uv`) for training bridge bidding agents. It contains a **deal sampler** (random bridge deals analyzed with the DDS double-dummy solver: tricks per strain and declarer, plus par score and contract) and a **bidding table**: four LLM players bid a deal in a LangGraph graph.

## Quick start

```bash
make install   # build DDS wheel + uv sync (see "Building DDS" below)
make test      # run the pytest suite
make sample    # print a random deal with its double-dummy analysis
make sample SEED=42   # same, but reproducible
make bid       # play one auction with LLM players (needs an API key)
make bid ARGS="--seed 42 --config config/bidding.toml"
make serve     # web UI on http://127.0.0.1:8000
make mlflow-ui # browse auction traces on http://127.0.0.1:5000
make export    # traced decisions -> data/decisions.jsonl
make collect ARGS="--count 50"  # many traced auctions (eval samples)
make eval      # traced auctions: distance from par per model
```

## Using the sampler

```python
from consts.cards import Vulnerability
from sampler import DealSampler

sampler = DealSampler(seed=42)  # seed is optional
deal, analysis = sampler.sample_and_analyze(Vulnerability.NONE)
print(DealSampler.format_report(deal, analysis))
```

The report contains the PBN string, the hands per seat, a strain-by-seat table of double-dummy tricks, and the par score and contract. `sample_deal()` and `analyze()` can also be used separately, and the models render themselves: `Deal.format()`, `Deal.to_dict()`, `Hand.to_str()`, `DealAnalysis.format()`.

Hands and deals can also be parsed back:

```python
from models.cards import Deal, Hand

hand = Hand.from_str("♠ AKQ  ♥ T98  ♦ J2  ♣ 5432")   # readable form
hand = Hand.from_str("AKQ.T98.J2.5432")              # PBN form
deal = Deal.from_dict({"N": "...", "E": "...", "S": "...", "W": "..."})
```

`Deal.from_dict` is the inverse of `Deal.to_dict`. `DealAnalysis.from_dds(table, par)` builds an analysis from raw `dds3.calc_dd_table` / `dds3.par` output. Parsing raises `ValueError` for malformed text, a hand without 13 distinct cards, a missing seat, or a card held by two seats.

## Bidding

`make bid` samples a deal, plays the auction and streams each step: the player's proposed call with its reasoning, then whether the call was accepted or rejected, and finally the auction table.

**How a turn works.** The graph (`create_supervisor()` in `src/agents/supervisor.py`) has two nodes:

- `player_bid` — asks the player on turn for a call. The player sees the dealer, the vulnerability, its own hand, the auction as a list (`NORTH: P`, `EAST: 1S`, ...) and only its own earlier reasoning. The system prompt names its seat, partner, opponents and convention.
- `route_bid_turn` — validates the proposed call against the auction. A legal call is added to the history. An illegal one is sent back with the rejected call and its reasoning, up to `max_try_nb` times (4 by default); after that the player is forced to pass.

After `route_bid_turn` the graph ends once the auction is over, otherwise the next player bids. Deal sampling is not part of the graph: the deal is given in the initial state as a `Deal`, and the seat on turn is always `history.next_seat`.

**Players.** Each seat is a chat model with structured output (`PlayerReply`: `reasoning` and `call`), built by `create_player()` in `src/agents/player.py` with LangChain's `init_chat_model`. Players are passed to the graph through the runtime context.

**Configuration** lives in `config/bidding.toml`, one table per seat:

```toml
[players.NORTH]
model = "google_genai:gemini-3.1-flash-lite"  # "<provider>:<model name>"
convention = "SAYC"                           # or "2/1 Force Game"
timeout = 60        # optional: seconds to wait for a reply
max_retries = 3     # optional: retries after a failed request
requests_per_minute = 14  # optional: request limit of the model
```

`max_retries` counts retries after the first request for every provider
(for `google_genai` models it is passed on as `max_retries + 1`, since
Google counts all attempts). Google retries 408, 429 and 5xx errors with
exponential backoff (about 1, 2, 4 s).

`requests_per_minute` paces calls to a model so it stays under the
provider's quota (the Gemini free tier allows 15 per minute per model).
All seats playing the same model share one limiter, also across
auctions running at the same time in one process (e.g. the web
server); the first seat's value counts. Calls are spaced evenly
(one every 60 / limit seconds), so a 15-20 call auction takes about a
minute at 14 per minute. The limiter is in memory: separate processes
(e.g. `make serve` and `make collect` at the same time) each have their
own and together can still exceed the quota.

To play a seat with Claude Code instead of an API model, use the `claude_code:` prefix with a model alias, e.g. `model = "claude_code:sonnet"` (or `opus`, `haiku`). The seat then runs `claude -p` from `src/agents/player_claude_code.py`: it needs the `claude` CLI on `PATH`, counts against your Claude subscription, takes several seconds per bid, runs with tools disabled and with the player prompt in place of the default Claude Code one, and starts in an empty temp directory so no `CLAUDE.md` is loaded. `timeout` and `max_retries` apply to the `claude` call. API and Claude Code seats can be mixed.

All four seats are required, and partners (NORTH/SOUTH, EAST/WEST) must play the same convention. API keys are read from the environment as the provider expects (e.g. `GOOGLE_API_KEY`).

**From code**, `src/agents/run_bidding.py` has `run_bidding(deal, config)` (takes a `Deal`, returns the final `BiddingState`) and `stream_bidding()` (yields LangGraph `(mode, chunk)` pairs, `updates` and `values`). Both take an optional `analysis` (`DealAnalysis` of the deal with the same vulnerability), used only by the tracing to score the result; without it the tracing runs DDS itself. `scripts/play_bidding.py` is a thin wrapper around them.

**Scoring.** `Contract.score(tricks, vulnerable)` gives the duplicate score of the declarer's side (part score / game / slam bonuses, doubled and redoubled overtricks, undertricks and insult). `ContractResult.from_history(history, analysis)` plays the final contract double dummy and compares it to par: `dd_tricks`, `result`, `score_ns`, `par_ns` and `vs_par = score_ns - par_ns`, all from North-South's view as DDS gives par (a passed-out deal scores 0). Par comes from `dds3.par`, which does not depend on the dealer.

## Web UI

`make serve` starts a FastAPI service (`src/web/`) with a small frontend:
sample a deal (seed, dealer, vulnerability), start the bidding and watch
it live — each proposal with its reasoning, rejected calls, the auction
grid — then the result in two columns: the double-dummy table (contract
cell highlighted) and, next to it, the bid contract with its
double-dummy tricks and score, the par score and contracts, and the
difference from par.
Players come from `config/bidding.toml`; set `BB_AGENTS_CONFIG` to use
another file. *Stop* ends the auction after the current model call.

API (interactive docs at `/docs`):

- `POST /api/deals` — body `{seed?, dealer, vulnerability}`; samples and
  analyzes a deal, returns its id, hands and DD analysis.
- `GET /api/deals/{id}` — a stored deal (kept in memory, latest 200).
- `GET /api/deals/{id}/bidding` — plays the auction as server-sent
  events: `proposal`, `accepted`, `rejected`, then `done` or `error`
  (models in `src/models/web/events.py`).
- `GET /api/config` — model and convention per seat.

## Tracing (MLflow)

Every auction played by `make bid`, the web UI or
`scripts/collect_samples.py` is recorded as one MLflow trace — for
debugging the LLM players and for collecting examples to evaluate
and train bidding agents.

**What a trace holds:**

```text
auction                 deal, dealer, vulnerability, players -> auction,
│                       contract, declarer, dd_tricks, score_ns,
│                       par_ns, vs_par (ContractResult fields)
└─ LangGraph            (autolog) every graph step
   └─ player_bid
      └─ bid_decision   BidObservation -> BidDecision (call,
         │              reasoning, legal); one per attempt
         └─ player / chat model / claude CLI call (prompt, reply,
                        tokens, cost)
```

The trace is tagged with `dealer`, `vulnerability`,
`model.<SEAT>`, `convention.<SEAT>`, `contract`, `declarer`, `score`,
`par` and `vs_par` (NS view), so it can be searched, e.g.
`tags.contract = '3NT by SOUTH'` or `tags.vs_par = '0'` (tags are
strings, so `<` / `>` do not compare numbers). `source`
says where it was played (`web`, `play` for `make bid`, `collect`
for `scripts/collect_samples.py`); collected traces also get
`batch`, one id per script run, e.g.
`tags.batch = 'collect-20261125-1402'`.

**Where it goes:** the SQLite file `data/mlflow.db` (no server
needed; `data/` is gitignored). Environment variables:

- `MLFLOW_TRACKING_URI` — another store, e.g. `http://localhost:5000`
  for a running `mlflow server`.
- `BB_AGENTS_EXPERIMENT` — experiment name (default `bidding`).
- `BB_AGENTS_TRACING=0` — turn tracing off.

**Collecting samples:** `scripts/collect_samples.py` plays many
auctions in a row (random deal, dealer and vulnerability), each one
traced with `source=collect` and the run's `batch`:

```bash
make collect ARGS="--count 50 --seed 1"
```

Options: `--count` (finished auctions, default 10), `--seed`,
`--config`, `--max-failures` (stop after N failed auctions in a row,
default 3).

**Export:** `make export` writes one JSON line per decision to
`data/decisions.jsonl` (`DecisionRecord`: observation, decision,
model, convention, full deal, contract, `finished`, `source`,
`score_ns`, `par_ns`, `vs_par`). Rejected
attempts are included with `legal: false`. Options via `ARGS`, e.g.
`make export ARGS="--max-traces 100 --out other.jsonl"`.
Export only some traces with `--tag KEY=VALUE` (repeatable, e.g.
`--tag source=collect --tag batch=collect-20261125-1402`) and/or a
raw MLflow filter, e.g. `--filter "tags.contract LIKE '%NT%'"` or
`--filter "tags.source IS NULL"`. All conditions are ANDed (MLflow
filters have no OR); `--max-traces` counts matching traces.

**In code:** MLflow stays out of the agents — they are only
decorated from `src/tracing/` (`@trace_decision` on `player_bid`,
`@trace_auction` on `stream_bidding`, `@trace_llm_call` on
`run_claude`). `setup_tracing(source, batch)` is called by the entry
points and sets the `source` / `batch` tags of every trace of the
process; tests run with tracing off (`tests/conftest.py`).

## Evaluation

`make eval` scores the finished auctions stored in MLflow; it makes
no model calls. Each final contract is played double dummy and
compared to par (par is taken for the side of the dealer, which bids
first). The result, `vs_par = score_ns - par_ns`, goes through a
reward shape g from `src/train/rewards.py`:

| Shape         | g(x)                              | Range              |
|---------------|-----------------------------------|--------------------|
| `imp`         | IMPs(x) / 24                      | [-1, 1]            |
| `linear`      | x / 1000                          | unbounded          |
| `tanh`        | tanh(x / 1000)                    | (-1, 1)            |
| `power p=3`   | sign(x) \|x / 1000\|^3, clipped   | [-1, 1]            |
| `power p=1/3` | sign(x) \|x / 1000\|^(1/3)        | unbounded          |

Every g is odd, so the reward is zero-sum: East-West get minus the
North-South reward. When one model plays all four seats, its average
reward is therefore always 0. The script reports instead the
**distance from par**, `-|g(vs_par)|` (0 is perfect), which scores
the whole table. That makes it the baseline for agents trained in
self-play.

```bash
make eval ARGS="--tag source=collect --bootstrap"
```

Per group (the four seat models, or the batch with
`--group-by batch`) it prints:

- the number of auctions and distinct deals; a deal bid more than
  once in a group counts once (its results are averaged);
- for each shape, the mean distance ± standard error (s / √n over
  deals) and, with `--bootstrap`, a 95% interval from resampling
  the deals (`--seed` makes it reproducible);
- the mean |score - par| in points and the share of auctions
  ending exactly at par;
- slams: deals where some seat takes 12+ tricks, how often a made
  slam was reached, slams bid and how many fail.

Options: the trace filters of `make export` (`--experiment`,
`--max-traces`, `--tag KEY=VALUE`, `--filter`), `--out PATH` (one
scored auction per JSON line) and `--save-deals PATH` (the distinct
deals with dealer and vulnerability; the eval set on which trained
agents can bid the same deals). Unfinished auctions are skipped and
counted.

Compare agents on the same deals: `train.paired_difference` gives
the mean per-deal difference ± its standard error, which removes how
hard each deal is. A difference larger than about 2 standard errors
is unlikely to be noise.

In code:

```python
from consts.cards import Seat, Vulnerability
from models.train import RewardConfig
from train import evaluate_auction

evaluation = evaluate_auction(
    deal, Seat.NORTH, Vulnerability.NONE,
    ["1H", "P", "4H", "P", "P", "P"],
    {"imp": RewardConfig(name="imp")},
)
evaluation.vs_par, evaluation.rewards, evaluation.distances
```

## Project layout

```text
bb_agents/
├── config/
│   └── bidding.toml          # model and convention per seat
├── scripts/
│   ├── play_bidding.py       # command behind `make bid`
│   ├── collect_samples.py    # many traced auctions (eval samples)
│   ├── export_decisions.py   # command behind `make export`
│   └── eval_agents.py        # command behind `make eval`
├── src/
│   ├── agents/
│   │   ├── player.py         # prompts, create_player
│   │   ├── player_claude_code.py  # players run through `claude -p`
│   │   ├── supervisor.py     # graph nodes, create_supervisor
│   │   └── run_bidding.py    # run_bidding, stream_bidding
│   ├── consts/
│   │   ├── cards.py          # Suit, Seat, Vulnerability (numbered as
│   │   │                     # DDS expects), ranks, PBN notation
│   │   ├── bidding.py        # Strain, CallType, auction rules,
│   │   │                     # duplicate scoring tables
│   │   ├── agents.py         # model request limits, config path
│   │   ├── tracing.py        # MLflow store, span names, tags
│   │   ├── train.py          # reward shapes, IMP table, defaults
│   │   └── web.py            # paths, deal store limits
│   ├── models/
│   │   ├── bidding/          # auction rules (Call, BiddingHistory,
│   │   │                     # Contract + scoring, ContractResult),
│   │   │                     # graph state, config
│   │   ├── cards/            # Card, Hand, Deal, Deck (shared by
│   │   │                     # the sampler and the bidding)
│   │   ├── sampler/          # DealAnalysis
│   │   ├── tracing/          # BidObservation, BidDecision,
│   │   │                     # AuctionSummary, DecisionRecord,
│   │   │                     # AuctionRecord
│   │   ├── train/            # RewardConfig, AuctionEvaluation
│   │   └── web/              # API schemas and bidding stream events
│   ├── sampler/              # DealSampler: dealing, DDS analysis, reports
│   ├── tracing/              # MLflow setup, span decorators, export
│   ├── train/                # rewards, evaluate_auction, stats
│   └── web/                  # FastAPI app, deal store, SSE events
│       └── static/           # frontend: index.html, app.js, style.css
├── tests/
│   ├── test_agents.py        # graph, prompts, config; no LLM calls
│   ├── test_bidding.py       # Call, BiddingHistory
│   ├── test_player_claude_code.py  # Claude Code player, CLI mocked
│   ├── test_cards.py         # Card, Hand, Deal, Deck; parsing
│   ├── test_sampler.py       # sampling, DDS analysis, reports
│   ├── test_web.py           # API and bidding stream; players scripted
│   ├── test_tracing.py       # traces, tags, export; temp SQLite store
│   ├── test_rewards.py       # reward shapes: zero-sum, bounds, IMPs
│   ├── test_evaluation.py    # scoring vs par, slams, stats
│   ├── conftest.py           # tracing off for all tests
│   └── test_smoke.py         # checks the DDS wheel
├── Makefile                  # `make help` lists targets
└── pyproject.toml
```

`.dds-src/` and `vendor/` are created by `make install`, `data/` by
the first traced auction; all are gitignored.

## Building DDS

Bridge analysis relies on the [DDS](https://github.com/dds-bridge/dds) double-dummy solver, which is built from source via Bazel and vendored as a local wheel. Prerequisites: `make`, [`bazelisk`](https://github.com/bazelbuild/bazelisk) (the recommended Bazel launcher — install it as `bazel` on your `PATH`), a C++ compiler (clang 15+ / GCC 11+), Python 3.14+, and `uv`.

DDS ships no `.bazelversion`, so the `build-dds` target writes one into the clone to pin the Bazel version bazelisk uses (default `7.4.1`, per DDS's recommended Bazel 7.x). Override with `make build-dds BAZEL_VERSION=7.x.y` if needed. DDS downloads its own LLVM/clang toolchain through Bazel, so no separate LLVM install is required.

To bootstrap the project end-to-end:

```bash
make install
```

This clones the DDS repo (pinned to `DDS_REF`, default `v3.0.0`) into `.dds-src/`, builds the `dds3` wheel via `bazel build -c opt //python:dds3_wheel_dist`, copies it into `vendor/`, and then runs `uv sync` so the wheel is installed into the project's virtual environment. The pinned DDS revision is configurable on the command line, e.g. `make build-dds DDS_REF=main`. Both `.dds-src/` and `vendor/` are gitignored — bumping `DDS_REF` and re-running `make install` is enough to refresh.

Other targets: `make sync` (re-run `uv sync` only), `make test` (run pytest), `make sample` (print a random analyzed deal), `make serve` (start the web UI), `make verify-dds` (run DDS's upstream tests), `make clean-dds` (drop DDS source + vendor wheel), `make clean` (also drops `.venv/` and `uv.lock`).
