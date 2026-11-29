# Airport Operations System

A locally hosted, beginner-readable airport simulation for CSC-203 Operating Systems. The Python engine is authoritative: it owns passenger records, scheduling decisions, stage completion, synchronization resources, event history, metrics, and aircraft state. The browser only renders those snapshots with responsive HTML/CSS and inline SVG.

## Run locally

1. Use Python 3.10 or newer.
2. Install the one web-server dependency:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Start the server:

   ```powershell
   python app.py
   ```

4. Open <http://127.0.0.1:5000>.

The simulation runs in memory and needs no database. A fixed seed makes passenger classes, service times, and optional aircraft events repeatable.

## Controls

- Choose 1–100 passengers, a check-in scheduling policy, one to three counters, one to three permits per gate, a seed, and whether to enable one seeded special-aircraft event (on by default in the demo).
- Start the trial. The consolidated passenger table always retains one row per configured passenger; its order and service values come from the backend.
- All passengers begin in a single ordered line on the outside road. The capacity-one entrance permit stays with a passenger through counter processing and is released only after they arrive in a registered exterior Waiting Queue slot. Configured counters remain capacity checked, but only one passenger may be in the Step 01 pipeline at once.
- Pause/resume preserves engine state. Step Forward advances to the next backend event while paused. Continue appears only after the backend reaches a stage checkpoint.
- Use the speed selector or spawn Cargo, Emergency, and Emergency Medical aircraft during an active trial. All aircraft join the same runway scheduler.
- Compare Algorithms runs FCFS, SJF, SRTF, Round Robin, Priority, and HRRN against an identical seeded workload.
- Restart and Main Menu ask before clearing an active trial.

## Guided stages

1. Entrance + Check-in — FCFS, Round Robin, SJF, SRTF, Priority, or HRRN.
2. Security — after every passenger has completed check-in, passengers leave the exterior Waiting Queue one at a time for their actual Crew, Business, or Economy multilevel queue. The scheduler and aging policy select security processing order. Screened passengers remain in their correctly spaced category section.
3. Boarding Gates — Crew, Business, and Economy continue through dedicated gates G1, G2, and G3. A passenger moves only after their gate's counting-semaphore permit is acquired; if that gate is full, they remain in their own Step 02 section. Boarding completion never returns anyone to the exterior queue. The map's gate lights show each permit's live availability.
4. Baggage Belt — a mutex-protected producer/consumer bounded buffer with six slots and explicit empty-slot/item counts runs in parallel with Security and Boarding before its own checkpoint.
5. Flight Information Board — deterministic lost-update demonstration, followed by mutex-protected updates.
6. Aircraft + Runway — priority queue, runway mutex, and visible taxi/takeoff/departure.

The exterior Waiting Queue is used only between check-in and security. Security admission is serialized until each passenger reaches their category queue, while the multilevel scheduler controls screening order. Passenger movement uses a fixed, backend-assigned orthogonal route through the airport map's configured walkable regions; development-mode validation rejects diagonal segments and paths through restricted map areas. Passengers slide at 120 map pixels per simulation second and remain stationary while waiting. Boarding dispatch respects each dedicated gate's configured semaphore capacity, and passengers stay in their category until a permit is available. Simulation time is advanced in capped fixed steps by the backend state endpoint. It does not jump after a browser tab loses focus. The FCFS tie-breaker is the original passenger creation sequence. Lower numeric priority values mean higher priority.

## Tests

Run the backend, API, scheduler, and synchronization tests with:

```powershell
python -m unittest discover -s tests -v
```

The airport artwork is a static PNG background at `static/images/airport-background.png`. Dynamic passengers, staff, aircraft, baggage, and gate indicators are rendered over it; their normalized positions, walkable regions, and restricted infrastructure are centralized in `static/data/airport-layout.json`. Orthogonal route planning and validation live in `navigation.py`.
