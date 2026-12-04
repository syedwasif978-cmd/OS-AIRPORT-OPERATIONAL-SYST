# Airport Operations System

An interactive, browser-based operating-systems project that simulates passenger and aircraft operations at an airport. The project makes scheduling, synchronization, resource capacity, queueing, and race-condition behavior visible through a live airport map, passenger table, resource indicators, and event log.

## Project at a glance

- **Backend:** Python 3.10+ and Flask.
- **Frontend:** HTML, CSS, and vanilla JavaScript; dynamic airport entities are rendered as SVG over a static airport map.
- **State model:** The Python `SimulationEngine` owns the simulation state. The browser requests snapshots and renders them; it does not decide scheduling or resource ownership.
- **Persistence:** Trial state is held in memory. There is no database or saved-trial history.
- **Reproducibility:** A seed controls generated passenger classes and service times, and can also make the optional runway event repeatable.
- **Simulation limits:** 1-20 passengers per trial. The browser presents FCFS and Round Robin for check-in; the backend also implements other scheduling policies and compares all six.

## Run locally

From the repository root, run these commands in PowerShell:

```powershell
python --version
python -m pip install -r requirements.txt
python app.py
```

Then open <http://127.0.0.1:5000>. Flask binds to `127.0.0.1:5000` with debug mode disabled. The only declared dependency is Flask.

Run the automated tests with:

```powershell
python -m unittest discover -s tests -v
```

## Using the dashboard

1. Select the passenger count (1-20) and check-in policy (FCFS or Round Robin).
2. Leave **Random aircraft** enabled to allow a seeded cargo, emergency, or medical aircraft event during the runway stage, or turn it off for a passenger-aircraft-only baseline.
3. Select **Start Simulation**. Passengers are generated from the backend workload, and the dashboard begins polling for state updates.
4. Use **Pause** to freeze the simulation, **Step Forward** to advance to the next relevant simulation event while paused, and **Continue to next step** at a completed-stage checkpoint.
5. Change simulation speed (0.5x, 1x, 2x, or 4x), inspect the event log, and select map entities to view their state.
6. During an active trial, use **Spawn** to add a cargo, emergency, or emergency-medical aircraft to the runway scheduler.
7. Select **Compare algorithms** to compare six policies against the same seeded single-counter workload.
8. **Restart** resets the engine. The UI confirms before clearing an active trial.

The browser UI exposes passenger count, FCFS/Round Robin, and the random-aircraft toggle. The backend `/api/start` endpoint additionally accepts `counter_count` and `gate_capacity` (each 1-3); both default to 1. The entrance permit still serializes the Step 01 pipeline to one passenger at a time.

## Simulation lifecycle

Trials progress through six guided stages. A stage reaches a checkpoint only after its backend completion conditions are met; the user then continues to the next stage.

| Stage | What happens | Operating-systems concept |
| --- | --- | --- |
| 1. Entrance + Check-in | Passengers arrive in stable creation order. One entrance permit admits a passenger through check-in; service time, waiting time, queue position, and completion are tracked. | FCFS, Round Robin, CPU scheduling, semaphore-controlled admission |
| 2. Security | Passengers leave the exterior waiting area for their Crew, Business, or Economy security queue. One passenger is screened at a time; category priority is adjusted by aging. | Multilevel queue scheduling, starvation mitigation |
| 3. Boarding Gates | Crew boards at G1, Business at G2, and Economy at G3. A passenger must acquire a permit for their own gate before moving to its processing slot. | Counting semaphores, bounded resource capacity |
| 4. Baggage Belt | Each passenger has a bag. A loader produces bags into a six-slot belt buffer and a handler consumes them for loading. Baggage work also runs during Security and Boarding. | Producer-consumer, bounded buffer, mutex |
| 5. Flight Information Board | A deterministic pair of unsynchronized updates reproduces a lost update; subsequent writes acquire and release a mutex. | Race condition, critical section, mutual exclusion |
| 6. Aircraft + Runway | Passenger, cargo, emergency, and medical aircraft enter a priority queue, taxi, acquire the runway mutex for takeoff, and depart. | Priority scheduling, aging for cargo, mutual exclusion |

### Scheduling policies

The `algorithms/` package contains selector functions used by the engine and comparison runner:

- **FCFS:** earliest arrival first; original creation sequence breaks ties.
- **SJF:** shortest original service burst among ready jobs.
- **SRTF:** shortest remaining service time.
- **Round Robin (RR):** stable ready-queue order with a 2.5-second service quantum in the engine/comparison model.
- **Priority:** lower numeric value means higher priority; ties use arrival time and creation sequence.
- **HRRN:** selects the highest response ratio, `(waiting time + remaining service time) / remaining service time`.

The Security stage has separate class queues with base priorities Crew 0, Business 1, Economy 2. Aging improves effective priority as a passenger waits (the Security selector uses a four-second aging interval). The comparison endpoint builds one seeded workload and runs all six selectors through a deterministic single-counter schedule; the comparison is intended to show policy trade-offs, not to replay the full airport stages.

The runway scheduler gives emergency and medical aircraft priority 0, passenger aircraft priority 4, and cargo priority 7. Waiting cargo improves its effective priority over time. Once an aircraft acquires the runway mutex for its takeoff roll, that segment is non-preemptible.

## State, time, and movement

`SimulationEngine` is the authoritative owner of trial state, passenger and aircraft records, stage progress, resource snapshots, event history, and metrics. The Flask application serves the initial page and JSON API. The browser polls `/api/state` approximately every 300 ms and renders the returned snapshot. Backend time advances only while the trial is running, in capped increments of at most 0.1 simulation seconds per internal step; a poll accounts for at most 0.5 seconds of elapsed wall time.

Passenger routes are planned in `navigation.py` using the walkable and restricted regions in `static/data/airport-layout.json`. Routes are orthogonal (horizontal/vertical), checked against restricted areas, and assigned by the backend. The browser animates those route snapshots; passengers do not move while waiting. The airport background is static (`static/images/airport-background.png`), while passengers, bags, aircraft, and gate permit lights are rendered dynamically.

The dashboard exposes the current stage and progress, simulation clock, passenger order/status/waiting information, selected-entity state, recent event log, resource occupancy, flight-board values, and live passenger metrics. The metrics include average waiting time, turnaround time, and response time. Algorithm comparison additionally reports throughput.

## API reference

All API responses use a JSON envelope: successful calls include `"ok": true`; invalid requests include `"ok": false` and an `"error"` message.

| Method and path | Purpose |
| --- | --- |
| `GET /api/state` | Get a state snapshot; advances the simulation while running. |
| `POST /api/start` | Start a trial. JSON fields: `capacity` (required, integer 1-20), `algorithm` (`FCFS`, `RR`, `SJF`, `SRTF`, `Priority`, or `HRRN`; default `FCFS`), optional `seed`, `random_events`, `counter_count` (1-3), and `gate_capacity` (1-3). |
| `POST /api/pause`, `POST /api/resume` | Pause or resume without discarding engine state. |
| `POST /api/step` | While paused, advance to the next relevant event. |
| `POST /api/continue` | Continue from a completed stage checkpoint. |
| `POST /api/restart` | Reset the current in-memory trial. |
| `POST /api/speed` | Set `speed` to `0.5`, `1`, `2`, or `4`. |
| `POST /api/spawn` | Add an aircraft with `aircraft_type`: `CARGO`, `EMERGENCY`, or `MEDICAL`. |
| `POST /api/select` | Select an entity using its `entity_id`. |
| `GET /api/compare?capacity=20&seed=42` | Compare six scheduling algorithms on a repeatable workload. Pass `capacity` from 1-20; although the route's omitted-parameter default is 25, that value fails engine validation. `seed` is optional. |

## Repository map

```text
app.py                         Flask page and JSON API routes
simulation.py                  Simulation state machine, stages, schedulers, resources
metrics.py                     Passenger metrics and deterministic policy comparison
airport_layout.py              Loads layout JSON and converts normalized map positions
navigation.py                  Orthogonal path planning and route validation
algorithms/                     FCFS, SJF, SRTF, RR, Priority, HRRN, and aging
synchronization/                Counting semaphore, mutex, bounded buffer, race demo
templates/index.html            Dashboard structure and controls
static/css/style.css            Responsive dashboard styles
static/js/app.js                Polling, state rendering, SVG entities, and interactions
static/data/airport-layout.json Airport map positions, walkable regions, and restrictions
static/images/                  Logo and airport background artwork
tests/test_simulation.py        Scheduler, navigation, synchronization, and API tests
CSC203_PROJECT_WRITEUP.md       Separate one-page CSC203 project writeup draft
```

## Design and implementation notes

- `SimulationEngine` serializes access to its mutable state with a reentrant lock and returns snapshots for the frontend.
- Counting semaphores track active permit owners and assert that `available + occupied = capacity`. Gate permits are released when boarding finishes; the entrance permit is released after a passenger reaches the exterior waiting queue.
- The baggage buffer tracks both empty slots and available items, checks that their counts reconcile with occupancy, and never accepts production while full or consumption while empty.
- Event records include simulation time, stage, event type, entity/resource identifiers, message, and (where relevant) a scheduling decision reason. The engine retains a bounded recent history.
- UI controls are disabled when their action is invalid for the current trial state. Backend input validation rejects unsupported capacities, policies, speeds, aircraft types, and state transitions.
- Because trial state is in process memory, restarting the server clears active trials. This prototype is designed for local demonstration, not durable storage or multi-user isolation.
