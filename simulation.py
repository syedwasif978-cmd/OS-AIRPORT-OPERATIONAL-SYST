import copy
import random
import threading
import time
from math import hypot

from algorithms import (
    fcfs,
    hrrn,
    multilevel_queue,
    priority_preemptive,
    round_robin,
    sjf,
    srtf,
)
from airport_layout import AIRPORT_LAYOUT, MAP_HEIGHT, MAP_WIDTH, airport_point
from metrics import passenger_metrics, run_schedule
from navigation import (
    direction_between,
    movement_instruction,
    plan_route,
    safe_standing_point,
    validate_route,
)
from synchronization.counting_semaphore import CountingSemaphore
from synchronization.mutex import Mutex
from synchronization.producer_consumer import BoundedBuffer
from synchronization.race_condition_demo import build_demo_events


STAGES = [
    {
        "id": "ARRIVAL_CHECKIN",
        "name": "Entrance + Check-in",
        "short_name": "Check-in",
        "concept": "FCFS / Round Robin",
        "explanation": "FCFS selects the earliest ready arrival; Round Robin gives each passenger a fair time quantum.",
    },
    {
        "id": "SECURITY",
        "name": "Security",
        "short_name": "Security",
        "concept": "Multilevel Queue + Aging",
        "explanation": "Crew, Business, and Economy use separate queues. Aging steadily improves long-waiting passengers' priority.",
    },
    {
        "id": "BOARDING",
        "name": "Boarding Gates",
        "short_name": "Boarding",
        "concept": "Counting Semaphore",
        "explanation": "Each gate permit admits one passenger; boarding blocks when all permits are in use.",
    },
    {
        "id": "BAGGAGE",
        "name": "Baggage Belt",
        "short_name": "Baggage",
        "concept": "Producer–Consumer",
        "explanation": "Loaders produce bags into a bounded buffer; handlers consume them without exceeding capacity.",
    },
    {
        "id": "FLIGHT_BOARD",
        "name": "Flight Information Board",
        "short_name": "Flight Board",
        "concept": "Race Condition + Mutex",
        "explanation": "A controlled lost update appears with Lock OFF; the mutex serializes both staff updates with Lock ON.",
    },
    {
        "id": "RUNWAY",
        "name": "Aircraft + Runway",
        "short_name": "Runway",
        "concept": "Priority Scheduling + Mutex",
        "explanation": "Emergency flights take priority at safe boundaries; the runway mutex allows only one aircraft at a time.",
    },
]

ALGORITHMS = {
    "FCFS": fcfs.select_next,
    "SJF": sjf.select_next,
    "SRTF": srtf.select_next,
    "RR": round_robin.select_next,
    "Priority": priority_preemptive.select_next,
    "HRRN": hrrn.select_next,
}

CLASS_COLORS = {
    "ECONOMY": {"top": "#3974c6", "bottom": "#253e6e"},
    "BUSINESS": {"top": "#a65bd1", "bottom": "#573078"},
    "CREW": {"top": "#f09b3f", "bottom": "#9b5420"},
}
AIRCRAFT_PRIORITY = {
    "EMERGENCY": 0,
    "MEDICAL": 0,
    "PASSENGER": 4,
    "CARGO": 7,
}
RUNWAY_PATH = [
    airport_point("runwayEntry"),
    airport_point("runwayTakeoffStart"),
    airport_point("runwayExit"),
]
EPSILON = 1e-8
SECURITY_QUEUE_CAPACITY = 6
class SimulationEngine:
    """Authoritative deterministic simulation state; the browser only renders snapshots."""

    def __init__(self):
        self.lock = threading.RLock()
        self._reset_state()

    def _reset_state(self):
        self.state = {
            "trial_id": None,
            "trial_status": "SETUP",
            "active_stage_index": 0,
            "active_stage": STAGES[0]["id"],
            "stage_progress": 0.0,
            "simulation_clock": 0.0,
            "stage_clock": 0.0,
            "speed": 1.0,
            "algorithm_name": "FCFS",
            "capacity": 25,
            "counter_count": 1,
            "gate_capacity": 1,
            "seed": None,
            "random_events": False,
            "selected_entity_id": None,
            "passengers": [],
            "staff": [],
            "aircraft": [],
            "bags": [],
            "event_log": [],
            "stage_work": {"planned_units": 0, "completed_units": 0},
            "current_selection_reason": "Ready to begin the trial.",
            "resources": {},
            "flight_board": {"G1": "10:30", "G2": "10:45", "G3": "11:00"},
            "race_events": [],
            "race_event_index": 0,
            "baggage_demo": {
                "producer_state": "READY",
                "consumer_state": "READY",
                "mutex_owner": None,
                "waiting_processes": [],
                "active_bag_id": None,
            },
            "race_demo": {
                "phase": "RACE",
                "mutex_owner": None,
                "waiting_processes": [],
                "processes": {
                    "Staff A": {"state": "READY", "operation": "Waiting", "field": "G1"},
                    "Staff B": {"state": "READY", "operation": "Waiting", "field": "G1"},
                },
                "previous_value": "10:30",
                "updated_value": "10:30",
                "expected_result": "11:20",
                "actual_result": "10:50",
                "lost_update": False,
            },
            "completed_stages": [],
            "random_spawn_at": None,
            "last_poll": time.monotonic(),
        }
        self.random = random.Random()
        self.event_counter = 0
        self.active_services = {}
        self.entrance_active_id = None
        self.entrance_semaphore = CountingSemaphore(1)
        self.state["resources"]["entrance_gate"] = self.entrance_semaphore.snapshot()
        self.security_active = None
        self.security_admission_active = None
        self.gate_semaphores = {}
        self.gate_timers = {}
        self.baggage_buffer = BoundedBuffer(6)
        self.baggage_produce_clock = 0.0
        self.baggage_consume_clock = 0.0
        self.baggage_producer_active_id = None
        self.baggage_consumer_active_id = None
        self.state["resources"]["baggage_buffer"] = self.baggage_buffer.snapshot()
        self.board_mutex = Mutex()
        self.runway_mutex = Mutex()
        self.runway_active_id = None
        self.runway_timer = 0.0
        self.runway_phase = ""
        self._stage_keys = ["ARRIVAL_CHECKIN", "SECURITY", "BOARDING"]

    def start_trial(
        self,
        capacity,
        algorithm="FCFS",
        seed=None,
        random_events=False,
        counter_count=1,
        gate_capacity=1,
    ):
        with self.lock:
            if isinstance(capacity, bool) or not isinstance(capacity, int):
                raise ValueError("Passenger capacity must be a whole number from 1 to 20.")
            if not 1 <= capacity <= 20:
                raise ValueError("Passenger capacity must be between 1 and 20.")
            if isinstance(counter_count, bool) or counter_count not in (1, 2, 3):
                raise ValueError("Choose one, two, or three check-in counters.")
            if isinstance(gate_capacity, bool) or gate_capacity not in (1, 2, 3):
                raise ValueError("Choose one, two, or three permits per gate.")
            if algorithm not in ALGORITHMS:
                raise ValueError("Choose FCFS, SJF, SRTF, RR, Priority, or HRRN.")
            self._reset_state()
            self.random = random.Random(seed)
            self.state.update(
                {
                    "trial_id": f"AOS-{int(time.time() * 1000)}",
                    "trial_status": "RUNNING",
                    "capacity": capacity,
                    "seed": seed,
                    "random_events": bool(random_events),
                    "algorithm_name": algorithm,
                    "counter_count": counter_count,
                    "gate_capacity": gate_capacity,
                    "selected_entity_id": "P001" if capacity else None,
                    "stage_work": {"planned_units": capacity, "completed_units": 0},
                    "random_spawn_at": None,
                }
            )
            classes = ["ECONOMY", "BUSINESS", "CREW"]
            passengers = []
            for index in range(capacity):
                passenger_class = self.random.choices(
                    classes, weights=(0.62, 0.27, 0.11), k=1
                )[0]
                color = CLASS_COLORS[passenger_class]
                arrival_time = round(index * 0.3, 2)
                service_time = round(self.random.uniform(1.5, 4.0), 2)
                passenger_id = f"P{index + 1:03d}"
                passengers.append(
                    {
                        "id": passenger_id,
                        "passenger_id": passenger_id,
                        "sequence": index,
                        "passenger_class": passenger_class,
                        "status": "ARRIVAL_LINE",
                        "arrival_time": arrival_time,
                        "service_time": service_time,
                        "burst_time": service_time,
                        "remaining_time": service_time,
                        "waiting_time": 0.0,
                        "turnaround_time": None,
                        "response_time": None,
                        "start_time": None,
                        "completion_time": None,
                        "priority": {"CREW": 0, "BUSINESS": 1, "ECONOMY": 2}[
                            passenger_class
                        ],
                        "effective_priority": {"CREW": 0, "BUSINESS": 1, "ECONOMY": 2}[
                            passenger_class
                        ],
                        "current_stage": STAGES[0]["id"],
                        "current_queue": "Outside Arrival Line",
                        "assigned_counter": None,
                        "assigned_gate": None,
                        "x": airport_point("arrivalLine", index)[0],
                        "y": airport_point("arrivalLine", index)[1],
                        "target_x": airport_point("arrivalLine", index)[0],
                        "target_y": airport_point("arrivalLine", index)[1],
                        "movement_state": "idle",
                        "movement_speed": 120.0,
                        "movement_waypoints": [],
                        "movement_waypoint_index": 0,
                        "movement_direction": None,
                        "movement_route_id": 0,
                        "visible": True,
                        "arrival_line_position": index,
                        "exterior_waiting_position": None,
                        "checkin_queue_counter": f"C{index % counter_count + 1}",
                        "checkin_queue_position": index // counter_count,
                        "security_queue_position": None,
                        "security_holding_position": None,
                        "gate_queue_position": None,
                        "gate_slot_position": None,
                        "outfit": {
                            "top_colour": color["top"],
                            "bottom_colour": color["bottom"],
                            "accessory": "briefcase" if passenger_class == "BUSINESS" else "carry-on",
                            "uniform_id": f"{passenger_class.lower()}-standard",
                        },
                        "stage_records": {
                            stage_key: {
                                "status": "NEW" if stage_key == "ARRIVAL_CHECKIN" else "WAITING",
                                "service_order": None,
                                "waiting_time": 0.0,
                                "service_start_time": None,
                                "service_completion_time": None,
                                "ready_since": None,
                            }
                            for stage_key in self._stage_keys
                        },
                    }
                )
            self.state["passengers"] = passengers
            self.state["bags"] = []
            self.baggage_buffer = BoundedBuffer(6)
            self.baggage_produce_clock = 0.0
            self.baggage_consume_clock = 0.0
            self.baggage_producer_active_id = None
            self.baggage_consumer_active_id = None
            self.state["staff"] = [
                self._create_staff("S001", "Check-in agent", *airport_point("staff", lane="checkin", index=0), "#3aa876"),
                self._create_staff("S002", "Check-in agent", *airport_point("staff", lane="checkin", index=1), "#3aa876"),
                self._create_staff("S003", "Check-in agent", *airport_point("staff", lane="checkin", index=2), "#3aa876"),
                self._create_staff("S004", "Security officer", *airport_point("staff", lane="security"), "#3aa876"),
                self._create_staff("S005", "Gate agent", *airport_point("staff", lane="gate"), "#3aa876"),
                self._create_staff("S006", "Baggage handler", *airport_point("staff", lane="baggage"), "#338d69"),
                self._create_staff("S007", "Board operator", *airport_point("staff", lane="board"), "#338d69"),
            ]
            self.state["aircraft"] = [
                self._create_aircraft("PASSENGER", "SCHEDULED", requested_time=0.0)
            ]
            self.state["resources"] = {
                "counters": [
                    {"id": f"C{index}", "occupant": None, "status": "IDLE"}
                    for index in range(1, counter_count + 1)
                ],
                "entrance_gate": self.entrance_semaphore.snapshot(),
                "security_lanes": {"CREW": 0, "BUSINESS": 0, "ECONOMY": 0},
                "gates": [],
                "baggage_buffer": self.baggage_buffer.snapshot(),
                "runway_mutex_owner": None,
                "flight_board_mutex_owner": None,
            }
            for bag in self.state["bags"]:
                self._log(
                    "BAG_CREATED",
                    f"{bag['id']} was associated with passenger {bag['owner_passenger_id']} and created.",
                    bag["id"],
                    "BAGGAGE",
                )
            if random_events:
                self.state["random_spawn_at"] = round(
                    self.random.uniform(8.0, 14.0), 2
                )
            self._log(
                "TRIAL_STARTED",
                f"Started {capacity} passengers with {algorithm}. Seed: {seed if seed is not None else 'random'}.",
            )
            for passenger in passengers:
                self._log(
                    "PASSENGER_SCHEDULED",
                    f"{passenger['id']} joined the outside arrival line at position {passenger['sequence'] + 1}.",
                    passenger["id"],
                    "ARRIVAL_LINE",
                )
            return self.snapshot()

    def _create_staff(self, staff_id, role, x, y, top_colour):
        return {
            "id": staff_id,
            "role": role,
            "uniform_id": "airport-staff-green",
            "top_colour": top_colour,
            "bottom_colour": "#315447",
            "x": float(x),
            "y": float(y),
        }

    def _create_aircraft(self, aircraft_type, status, requested_time=None):
        aircraft_id = f"A{len(self.state['aircraft']) + 1:03d}"
        if aircraft_type in ("EMERGENCY", "MEDICAL"):
            parking_bay = "EMERGENCY"
            x, y = airport_point("emergencyBay")
        else:
            occupied_bays = {
                aircraft["parking_bay"]
                for aircraft in self.state["aircraft"]
                if aircraft["status"] != "DEPARTED"
            }
            parking_bay = next(
                (
                    f"BAY{index + 1}"
                    for index in range(3)
                    if f"BAY{index + 1}" not in occupied_bays
                ),
                None,
            )
            if parking_bay is None:
                raise ValueError("All three regular aircraft parking bays are occupied.")
            x, y = airport_point("aircraftBay", int(parking_bay[-1]) - 1)
        return {
            "id": aircraft_id,
            "aircraft_type": aircraft_type,
            "priority": AIRCRAFT_PRIORITY[aircraft_type],
            "effective_priority": AIRCRAFT_PRIORITY[aircraft_type],
            "status": status,
            "requested_time": (
                self.state["simulation_clock"]
                if requested_time is None
                else requested_time
            ),
            "runway_queue_position": None,
            "mutex_state": "UNLOCKED",
            "x": x,
            "y": y,
            "target_x": x,
            "target_y": y,
            "heading": 0.0,
            "movement_state": "parked",
            "speed": 900.0,
            "path_index": 0,
            "manifest_count": self.state["capacity"],
            "parking_bay": parking_bay,
            "visible": True,
        }

    def _log(self, event_type, message, entity_id=None, resource_id=None, reason=None):
        self.event_counter += 1
        event = {
            "event_id": self.event_counter,
            "simulation_time": round(self.state["simulation_clock"], 2),
            "stage_id": self.state["active_stage"],
            "event_type": event_type,
            "entity_id": entity_id,
            "resource_id": resource_id,
            "message": message,
            "decision_reason": reason,
        }
        self.state["event_log"].append(event)
        if len(self.state["event_log"]) > 300:
            self.state["event_log"] = self.state["event_log"][-300:]
        return event

    def poll(self):
        with self.lock:
            now = time.monotonic()
            elapsed = min(max(0.0, now - self.state["last_poll"]), 0.5)
            self.state["last_poll"] = now
            if self.state["trial_status"] == "RUNNING":
                self.advance(elapsed * self.state["speed"])
            return self.snapshot()

    def advance(self, seconds):
        """Advance in capped fixed steps so inactive browser tabs cannot skip events."""
        with self.lock:
            if self.state["trial_status"] != "RUNNING":
                return self.snapshot()
            remaining = min(max(0.0, float(seconds)), 5.0)
            while remaining > EPSILON and self.state["trial_status"] == "RUNNING":
                step = min(0.1, remaining)
                self.state["simulation_clock"] = round(
                    self.state["simulation_clock"] + step, 6
                )
                self.state["stage_clock"] = round(
                    self.state["stage_clock"] + step, 6
                )
                self._update_movement(step)
                self._maybe_spawn_random_aircraft()
                stage = self.state["active_stage"]
                if stage == "ARRIVAL_CHECKIN":
                    self._tick_checkin(step)
                elif stage == "SECURITY":
                    self._tick_security(step)
                elif stage == "BOARDING":
                    self._tick_boarding(step)
                elif stage == "BAGGAGE":
                    self._tick_baggage(step)
                elif stage == "FLIGHT_BOARD":
                    self._tick_flight_board()
                elif stage == "RUNWAY":
                    self._tick_runway(step)
                if stage in ("SECURITY", "BOARDING"):
                    self._tick_baggage(step)
                remaining = round(remaining - step, 8)
            return self.snapshot()

    def _update_movement(self, seconds):
        for passenger in self.state["passengers"]:
            if passenger["movement_state"] == "walking":
                self._advance_passenger_movement(passenger, seconds)

        for collection in (self.state["aircraft"], self.state["bags"]):
            for entity in collection:
                if entity["movement_state"] not in (
                    "taxiing",
                    "takeoff",
                    "departed",
                    "belt_moving",
                ):
                    continue
                dx = entity["target_x"] - entity["x"]
                dy = entity["target_y"] - entity["y"]
                distance = hypot(dx, dy)
                if distance <= 0.5:
                    entity["x"] = entity["target_x"]
                    entity["y"] = entity["target_y"]
                    if entity["movement_state"] == "belt_moving":
                        entity["movement_state"] = "idle"
                        if collection is self.state["bags"]:
                            self._log(
                                "BAG_REACHED_DESTINATION",
                                f"{entity['id']} reached its assigned baggage position.",
                                entity["id"],
                                "BELT",
                            )
                    continue
                step = min(distance, entity.get("movement_speed", entity.get("speed", 50)) * seconds)
                entity["x"] += dx / distance * step
                entity["y"] += dy / distance * step
                if step >= distance:
                    entity["x"] = entity["target_x"]
                    entity["y"] = entity["target_y"]
                    if entity["movement_state"] == "belt_moving":
                        entity["movement_state"] = "idle"
                        if collection is self.state["bags"]:
                            self._log(
                                "BAG_REACHED_DESTINATION",
                                f"{entity['id']} reached its assigned baggage position.",
                                entity["id"],
                                "BELT",
                            )

    def _advance_passenger_movement(self, passenger, seconds):
        remaining_distance = passenger["movement_speed"] * seconds
        waypoints = passenger["movement_waypoints"]
        while (
            remaining_distance > EPSILON
            and passenger["movement_waypoint_index"] < len(waypoints)
        ):
            destination = waypoints[passenger["movement_waypoint_index"]]
            current = (passenger["x"], passenger["y"])
            direction = direction_between(current, destination)
            passenger["movement_direction"] = direction
            distance = abs(destination[0] - current[0]) + abs(destination[1] - current[1])
            if distance <= EPSILON:
                passenger["x"], passenger["y"] = destination
                passenger["movement_waypoint_index"] += 1
                continue
            step = min(distance, remaining_distance)
            if direction == "RIGHT":
                passenger["x"] += step
            elif direction == "LEFT":
                passenger["x"] -= step
            elif direction == "DOWN":
                passenger["y"] += step
            else:
                passenger["y"] -= step
            remaining_distance -= step
            if step + EPSILON >= distance:
                passenger["x"], passenger["y"] = destination
                passenger["movement_waypoint_index"] += 1

        if passenger["movement_waypoint_index"] >= len(waypoints):
            passenger["x"] = passenger["target_x"]
            passenger["y"] = passenger["target_y"]
            passenger["movement_state"] = "idle"
            passenger["movement_direction"] = None
            self._log(
                "PASSENGER_MOVED",
                f"{passenger['id']} arrived at {passenger['current_queue']}.",
                passenger["id"],
                passenger.get("assigned_counter"),
            )
        else:
            next_waypoint = waypoints[passenger["movement_waypoint_index"]]
            passenger["movement_direction"] = direction_between(
                (passenger["x"], passenger["y"]), next_waypoint
            )

    def _stage_record(self, passenger, stage=None):
        key = stage or self.state["active_stage"]
        return passenger["stage_records"].get(key)

    def _set_passenger_stage(self, passenger, status, stage=None):
        record = self._stage_record(passenger, stage)
        if record is not None:
            record["status"] = status
        passenger["status"] = status
        passenger["current_stage"] = stage or self.state["active_stage"]

    def _move_passenger(self, passenger, point, status, queue_name, resource_id=None):
        destination = (float(point[0]), float(point[1]))
        current_target = (passenger["target_x"], passenger["target_y"])
        if passenger["movement_state"] != "idle":
            if current_target == destination:
                return
            raise RuntimeError(
                f"{passenger['id']} cannot receive a new destination before arriving."
            )
        route = plan_route((passenger["x"], passenger["y"]), destination)
        if __debug__:
            validate_route(route)
        passenger["movement_route_id"] += 1
        passenger["movement_waypoints"] = route
        passenger["movement_waypoint_index"] = 1 if len(route) > 1 else len(route)
        passenger["movement_direction"] = (
            direction_between(route[0], route[1]) if len(route) > 1 else None
        )
        passenger["target_x"], passenger["target_y"] = destination
        passenger["movement_state"] = "walking" if len(route) > 1 else "idle"
        passenger["status"] = status
        passenger["current_queue"] = queue_name
        if resource_id is not None:
            passenger["assigned_resource"] = resource_id

    def _exterior_wait_point(self, passenger):
        position = passenger["exterior_waiting_position"]
        capacity = self.state["capacity"]
        queue_layout = AIRPORT_LAYOUT["exteriorWait"]
        columns = min(capacity, queue_layout["columns"])
        queue_position = (
            position if position is not None else passenger["sequence"]
        )
        row_count = (capacity + columns - 1) // columns
        center_x = queue_layout["center"][0] * MAP_WIDTH
        center_y = queue_layout["center"][1] * MAP_HEIGHT

        def queue_slot(index):
            row, column = divmod(index, columns)
            row_size = min(columns, capacity - row * columns)
            return (
                round(
                    center_x
                    + (column - (row_size - 1) / 2)
                    * queue_layout["columnStep"]
                    * MAP_WIDTH,
                    2,
                ),
                round(
                    center_y
                    + (row - (row_count - 1) / 2)
                    * queue_layout["rowStep"]
                    * MAP_HEIGHT,
                    2,
                ),
            )

        assigned_point = queue_slot(queue_position)
        assigned_indices = {
            item["exterior_waiting_position"]
            for item in self.state["passengers"]
            if item is not passenger and item["exterior_waiting_position"] is not None
        }
        reserved_points = [
            (item["target_x"], item["target_y"])
            for item in self.state["passengers"]
            if item is not passenger and item["exterior_waiting_position"] is not None
        ]
        for index in range(capacity):
            if index == position or index in assigned_indices:
                continue
            reserved_points.append(queue_slot(index))
        return safe_standing_point(
            assigned_point,
            "exterior-waiting-area",
            reserved_points,
        )

    def _compact_arrival_line(self):
        waiting = sorted(
            (
                passenger
                for passenger in self.state["passengers"]
                if passenger["status"] == "ARRIVAL_LINE"
            ),
            key=lambda passenger: passenger["sequence"],
        )
        for position, passenger in enumerate(waiting):
            passenger["arrival_line_position"] = position
            point = airport_point("arrivalLine", position)
            if (
                (passenger["target_x"], passenger["target_y"]) != point
                and passenger["movement_state"] == "idle"
            ):
                self._move_passenger(
                    passenger,
                    point,
                    "ARRIVAL_LINE",
                    "Outside Arrival Line",
                    "ARRIVAL_LINE",
                )

    def _tick_checkin(self, seconds):
        clock = self.state["simulation_clock"]
        active = (
            self._passenger(self.entrance_active_id)
            if self.entrance_active_id is not None
            else None
        )
        if active is not None:
            record = self._stage_record(active)
            counter = next(
                item
                for item in self.state["resources"]["counters"]
                if item["id"] == active["assigned_counter"]
            ) if active["assigned_counter"] else None

            if active["status"] == "MOVING_TO_ENTRANCE" and active["movement_state"] == "idle":
                active["status"] = "WAITING_AT_ENTRANCE"
                active["current_queue"] = "Entrance Gate"
                self._log(
                    "ENTRANCE_REACHED",
                    f"{active['id']} reached the entrance gate.",
                    active["id"],
                    "ENTRANCE",
                )
            elif active["status"] in ("WAITING_AT_ENTRANCE", "WAITING_FOR_CHECKIN"):
                ready = [
                    active
                ] if active["movement_state"] == "idle" else []
                selected = ALGORITHMS[self.state["algorithm_name"]](ready, clock)
                if selected is not None and counter is not None and counter["occupant"] is None:
                    ready_since = record["ready_since"]
                    wait = max(
                        0.0,
                        clock - (ready_since if ready_since is not None else clock),
                    )
                    record["waiting_time"] += wait
                    record["ready_since"] = None
                    if record["service_order"] is None:
                        record["service_order"] = (
                            1
                            + sum(
                                1
                                for item in self.state["passengers"]
                                if self._stage_record(item)["service_order"] is not None
                            )
                        )
                    active["waiting_time"] = record["waiting_time"]
                    self._move_passenger(
                        active,
                        airport_point("checkinCounter", int(counter["id"][1:]) - 1),
                        "MOVING_TO_CHECKIN",
                        counter["id"],
                        counter["id"],
                    )
                    record["status"] = "MOVING_TO_CHECKIN"
                    counter["occupant"] = active["id"]
                    counter["status"] = "BUSY"
                    self.active_services[counter["id"]] = {
                        "entity_id": active["id"],
                        "remaining": active["remaining_time"],
                        "quantum_remaining": 2.5,
                        "phase": "MOVING",
                    }
                    self.state["selected_entity_id"] = active["id"]
                    reason = self._selection_reason(active, ready, clock)
                    self.state["current_selection_reason"] = reason
                    self._log(
                        "DISPATCH",
                        f"{active['id']} selected for check-in at {counter['id']}.",
                        active["id"],
                        counter["id"],
                        reason,
                    )
            elif active["status"] == "MOVING_TO_CHECKIN" and active["movement_state"] == "idle":
                service = self.active_services[counter["id"]]
                service["phase"] = "PROCESSING"
                record["status"] = "CHECKIN_PROCESSING"
                record["service_start_time"] = clock
                active["status"] = "CHECKIN_PROCESSING"
                active["start_time"] = clock
                if active["response_time"] is None:
                    active["response_time"] = clock - active["arrival_time"]
                self._log(
                    "PROCESSING_STARTED",
                    f"{active['id']} arrived at {counter['id']}; check-in processing began.",
                    active["id"],
                    counter["id"],
                )
            elif active["status"] == "MOVING_TO_CHECKIN_QUEUE" and active["movement_state"] == "idle":
                active["status"] = "WAITING_FOR_CHECKIN"
                active["current_queue"] = counter["id"] + " queue"
            elif active["status"] == "CHECKIN_PROCESSING":
                service = self.active_services[counter["id"]]
                service["remaining"] = max(0.0, service["remaining"] - seconds)
                if self.state["algorithm_name"] == "RR":
                    service["quantum_remaining"] = max(
                        0.0, service["quantum_remaining"] - seconds
                    )
                active["remaining_time"] = round(service["remaining"], 2)
                if service["remaining"] <= EPSILON:
                    record["status"] = "COMPLETED"
                    record["service_completion_time"] = clock
                    active["completion_time"] = clock
                    active["turnaround_time"] = clock - active["arrival_time"]
                    active["remaining_time"] = 0.0
                    counter["occupant"] = None
                    counter["status"] = "IDLE"
                    del self.active_services[counter["id"]]
                    occupied = sum(
                        item["exterior_waiting_position"] is not None
                        for item in self.state["passengers"]
                    )
                    active["exterior_waiting_position"] = occupied
                    self._move_passenger(
                        active,
                        self._exterior_wait_point(active),
                        "MOVING_TO_EXTERIOR_WAITING_QUEUE",
                        "Exterior Waiting Queue",
                    )
                    self._log(
                        "PROCESSING_COMPLETED",
                        f"{active['id']} completed check-in at {counter['id']}.",
                        active["id"],
                        counter["id"],
                    )
                elif (
                    self.state["algorithm_name"] == "RR"
                    and service["quantum_remaining"] <= EPSILON
                ):
                    record["status"] = "WAITING"
                    record["ready_since"] = clock
                    active["checkin_queue_position"] = 0
                    counter["occupant"] = None
                    counter["status"] = "IDLE"
                    del self.active_services[counter["id"]]
                    self._move_passenger(
                        active,
                        airport_point("checkinQueue", 0, lane=counter["id"]),
                        "MOVING_TO_CHECKIN_QUEUE",
                        counter["id"] + " queue",
                        counter["id"],
                    )
                    self._log(
                        "QUANTUM_EXPIRE",
                        f"{active['id']} used its time quantum and rejoined the ready queue.",
                        active["id"],
                        counter["id"],
                        "Round Robin time quantum expired; remaining service time is preserved.",
                    )
            elif (
                active["status"] == "MOVING_TO_EXTERIOR_WAITING_QUEUE"
                and active["movement_state"] == "idle"
            ):
                active["status"] = "WAITING_AFTER_STEP_01"
                record["status"] = "COMPLETED"
                self.entrance_semaphore.release(active["id"])
                if not any(
                    bag["owner_passenger_id"] == active["id"]
                    for bag in self.state["bags"]
                ):
                    bag_id = f"B{len(self.state['bags']) + 1:03d}"
                    self.state["bags"].append({
                        "id": bag_id,
                        "owner_passenger_id": active["id"],
                        "bag_type": "carry-on",
                        "status": "CREATED",
                        "lifecycle": "CREATED",
                        "producer_id": None,
                        "consumer_id": None,
                        "x": 0.0,
                        "y": 0.0,
                        "target_x": 0.0,
                        "target_y": 0.0,
                        "movement_state": "idle",
                        "movement_speed": 150.0,
                        "buffer_position": None,
                        "visible": False,
                    })
                    self._log(
                        "BAG_CREATED",
                        f"{bag_id} was associated with passenger {active['id']} and created.",
                        bag_id,
                        "BAGGAGE",
                    )
                self._log(
                    "WAITING_QUEUE_REGISTERED",
                    f"{active['id']} reached and registered in the exterior Waiting Queue.",
                    active["id"],
                    "EXTERIOR_WAITING_QUEUE",
                )
                self.entrance_active_id = None

        if self.entrance_active_id is None:
            front = min(
                (
                    passenger
                    for passenger in self.state["passengers"]
                    if passenger["status"] == "ARRIVAL_LINE"
                    and passenger["movement_state"] == "idle"
                    and passenger["arrival_time"] <= clock + EPSILON
                ),
                key=lambda passenger: passenger["sequence"],
                default=None,
            )
            if front is not None and self.entrance_semaphore.acquire(front["id"]):
                self.entrance_active_id = front["id"]
                front["assigned_counter"] = front["checkin_queue_counter"]
                record = self._stage_record(front)
                record["status"] = "WAITING"
                record["ready_since"] = front["arrival_time"]
                self._move_passenger(
                    front,
                    airport_point("entrance"),
                    "MOVING_TO_ENTRANCE",
                    "Entrance Gate",
                    "ENTRANCE",
                )
                self.state["selected_entity_id"] = front["id"]
                self._log(
                    "ENTRANCE_ADMITTED",
                    f"{front['id']} acquired the single entrance permit and left the outside line.",
                    front["id"],
                    "ENTRANCE",
                )
                self._compact_arrival_line()

        completed = sum(
            1
            for passenger in self.state["passengers"]
            if self._stage_record(passenger)["status"] == "COMPLETED"
        )
        self.state["resources"]["entrance_gate"] = self.entrance_semaphore.snapshot()
        planned = self.state["capacity"]
        self._set_progress(completed, planned)
        if (
            completed == planned
            and self.entrance_active_id is None
            and self.entrance_semaphore.snapshot()["available"] == 1
            and all(
                passenger["status"] == "WAITING_AFTER_STEP_01"
                and passenger["movement_state"] == "idle"
                and passenger["exterior_waiting_position"] is not None
                for passenger in self.state["passengers"]
            )
            and all(counter["occupant"] is None for counter in self.state["resources"]["counters"])
        ):
            self._complete_stage(
                "Every passenger completed check-in and reached the exterior Waiting Queue; the entrance and counters are clear."
            )

    def _selection_reason(self, selected, candidates, clock):
        algorithm = self.state["algorithm_name"]
        if algorithm == "FCFS":
            return "Earliest arrival among READY passengers; creation sequence breaks ties."
        if algorithm == "SJF":
            return f"Shortest service burst ({selected['service_time']:.2f} seconds) among READY passengers."
        if algorithm == "SRTF":
            return f"Shortest remaining time ({selected['remaining_time']:.2f} seconds) among READY passengers."
        if algorithm == "RR":
            return "Head of the stable ready queue; each dispatch receives up to 2.5 seconds."
        if algorithm == "Priority":
            return f"Highest effective priority ({selected['effective_priority']}) among READY passengers."
        if algorithm == "HRRN":
            wait = max(0.0, clock - selected.get("arrival_time", clock))
            ratio = (wait + selected["remaining_time"]) / max(selected["remaining_time"], 0.001)
            return f"Highest response ratio next: {ratio:.2f}."
        return "Selected by the backend scheduling policy."

    def _tick_security(self, seconds):
        clock = self.state["simulation_clock"]
        stage_id = "SECURITY"
        for passenger in self.state["passengers"]:
            if (
                passenger["status"] == "MOVING_TO_SECURITY_QUEUE"
                and passenger["movement_state"] == "idle"
            ):
                passenger["status"] = "WAITING_FOR_SECURITY"
                passenger["current_queue"] = (
                    passenger["passenger_class"].title() + " security queue"
                )
                if self.security_admission_active == passenger["id"]:
                    self.security_admission_active = None
        if self.security_active is not None:
            passenger = self._passenger(self.security_active["entity_id"])
            record = self._stage_record(passenger, stage_id)
            if self.security_active["phase"] == "MOVING":
                if passenger["movement_state"] == "idle":
                    self.security_active["phase"] = "PROCESSING"
                    self.security_active["remaining"] = 0.55
                    record["status"] = "SECURITY_PROCESSING"
                    record["service_start_time"] = clock
                    passenger["status"] = "SECURITY_PROCESSING"
                    self._log(
                        "SECURITY_STARTED",
                        f"{passenger['id']} arrived at security and screening began.",
                        passenger["id"],
                        passenger["passenger_class"],
                    )
            else:
                self.security_active["remaining"] = max(
                    0.0, self.security_active["remaining"] - seconds
                )
            if (
                self.security_active is not None
                and self.security_active["phase"] == "PROCESSING"
                and self.security_active["remaining"] <= EPSILON
            ):
                record["status"] = "COMPLETED"
                record["service_completion_time"] = clock
                passenger["status"] = "SECURITY_COMPLETED"
                passenger["remaining_time"] = 0.0
                lane = passenger["passenger_class"]
                holding_position = sum(
                    1
                    for item in self.state["passengers"]
                    if item["passenger_class"] == lane
                    and item["security_holding_position"] is not None
                )
                passenger["security_holding_position"] = holding_position
                self._move_passenger(
                    passenger,
                    airport_point("securityHolding", holding_position, lane=lane),
                    "SECURITY_COMPLETED",
                    lane.title() + " security area",
                )
                self.state["resources"]["security_lanes"][
                    lane
                ] -= 1
                self._log(
                    "SECURITY_CLEARED",
                    f"{passenger['id']} cleared security.",
                    passenger["id"],
                    passenger["passenger_class"],
                )
                self.security_active = None
        if self.security_admission_active is None:
            external = [
                passenger
                for passenger in self.state["passengers"]
                if passenger["status"] == "WAITING_QUEUE_FOR_SECURITY"
                and passenger["movement_state"] == "idle"
                and sum(
                    1
                    for member in self.state["passengers"]
                    if member["passenger_class"] == passenger["passenger_class"]
                    and member["status"]
                    in (
                        "MOVING_TO_SECURITY_QUEUE",
                        "WAITING_FOR_SECURITY",
                        "MOVING_TO_SECURITY",
                        "SECURITY_PROCESSING",
                    )
                )
                < SECURITY_QUEUE_CAPACITY
            ]
            selected = min(
                external,
                key=lambda item: (item["arrival_time"], item["sequence"]),
                default=None,
            )
            if selected is not None:
                lane = selected["passenger_class"]
                lane_members = [
                    passenger
                    for passenger in self.state["passengers"]
                    if passenger["passenger_class"] == lane
                    and passenger["status"]
                    in (
                        "MOVING_TO_SECURITY_QUEUE",
                        "WAITING_FOR_SECURITY",
                        "MOVING_TO_SECURITY",
                        "SECURITY_PROCESSING",
                    )
                ]
                selected["security_queue_position"] = len(lane_members)
                self._move_passenger(
                    selected,
                    airport_point(
                        "securityQueue",
                        selected["security_queue_position"],
                        lane=lane,
                    ),
                    "MOVING_TO_SECURITY_QUEUE",
                    lane.title() + " security queue",
                    lane,
                )
                self.security_admission_active = selected["id"]
                self.state["resources"]["security_lanes"][lane] += 1
                self._log(
                    "SECURITY_QUEUE_ADMIT",
                    f"{selected['id']} left exterior holding for the {lane.title()} security queue.",
                    selected["id"],
                    lane,
                )
        if self.security_active is None:
            ready = [
                passenger
                for passenger in self.state["passengers"]
                if passenger["status"] == "WAITING_FOR_SECURITY"
                and self._stage_record(passenger, stage_id)["status"] == "WAITING"
                and passenger["movement_state"] == "idle"
            ]
            selected = multilevel_queue.select_next(ready, clock, 4.0)
            if selected:
                record = self._stage_record(selected, stage_id)
                record["waiting_time"] += max(0.0, clock - record["ready_since"])
                record["ready_since"] = None
                record["service_order"] = (
                    1
                    + sum(
                        1
                        for item in self.state["passengers"]
                        if self._stage_record(item, stage_id)["service_order"] is not None
                    )
                )
                record["status"] = "MOVING_TO_SECURITY"
                selected["effective_priority"] = record.get(
                    "effective_priority", selected["priority"]
                )
                self._move_passenger(
                    selected,
                    airport_point(
                        "securityScanner",
                        lane=selected["passenger_class"],
                    ),
                    "MOVING_TO_SECURITY",
                    selected["passenger_class"].title() + " security scanner",
                    selected["passenger_class"],
                )
                self.security_active = {
                    "entity_id": selected["id"],
                    "remaining": 0.0,
                    "phase": "MOVING",
                }
                self.state["selected_entity_id"] = selected["id"]
                self.state["current_selection_reason"] = (
                    f"{selected['passenger_class'].title()} lane selected at effective priority "
                    f"{selected['effective_priority']}; aging interval is 4 seconds."
                )
                self._log(
                    "SECURITY_DISPATCH",
                    f"{selected['id']} left the {selected['passenger_class'].title()} queue for screening.",
                    selected["id"],
                    selected["passenger_class"],
                    self.state["current_selection_reason"],
                )
        completed = sum(
            1
            for passenger in self.state["passengers"]
            if self._stage_record(passenger, stage_id)["status"] == "COMPLETED"
        )
        self._set_progress(completed, self.state["capacity"])
        if (
            completed == self.state["capacity"]
            and self.security_active is None
            and all(passenger["movement_state"] == "idle" for passenger in self.state["passengers"])
        ):
            self._complete_stage("All passengers cleared security; every class lane is empty.")

    def _tick_boarding(self, seconds):
        clock = self.state["simulation_clock"]
        for gate_id, semaphore in self.gate_semaphores.items():
            for passenger_id in list(semaphore.active_ids):
                passenger = self._passenger(passenger_id)
                record = self._stage_record(passenger, "BOARDING")
                timer = self.gate_timers[gate_id][passenger_id]
                if timer is None:
                    if passenger["movement_state"] != "idle":
                        continue
                    timer = 0.75
                    record["status"] = "BOARDING"
                    record["service_start_time"] = clock
                    passenger["status"] = "BOARDING"
                    self._log(
                        "BOARDING_STARTED",
                        f"{passenger_id} arrived at {gate_id}; boarding began.",
                        passenger_id,
                        gate_id,
                    )
                    self.gate_timers[gate_id][passenger_id] = timer
                    continue
                timer = timer - seconds
                self.gate_timers[gate_id][passenger_id] = timer
                if timer <= EPSILON:
                    semaphore.release(passenger_id)
                    del self.gate_timers[gate_id][passenger_id]
                    record["status"] = "COMPLETED"
                    record["service_completion_time"] = clock
                    passenger["status"] = "COMPLETED"
                    passenger["current_queue"] = "Boarded at " + gate_id
                    passenger["gate_slot_position"] = None
                    passenger["visible"] = False
                    self._log(
                        "PERMIT_RELEASED",
                        f"{passenger_id} finished boarding and released a gate permit.",
                        passenger_id,
                        gate_id,
                    )
        category_gates = {
            "CREW": "G1",
            "BUSINESS": "G2",
            "ECONOMY": "G3",
        }
        for category, gate_id in category_gates.items():
            semaphore = self.gate_semaphores[gate_id]
            if semaphore.snapshot()["available"] == 0:
                continue
            selected = min(
                (
                    passenger
                    for passenger in self.state["passengers"]
                    if passenger["passenger_class"] == category
                    and passenger["status"] == "WAITING_FOR_GATE_IN_CATEGORY"
                    and passenger["movement_state"] == "idle"
                ),
                key=lambda passenger: (passenger["arrival_time"], passenger["sequence"]),
                default=None,
            )
            if selected is None:
                continue
            occupied_slots = {
                passenger["gate_slot_position"]
                for passenger in self.state["passengers"]
                if passenger["assigned_gate"] == gate_id
                and passenger["gate_slot_position"] is not None
            }
            slot_position = next(
                position
                for position in range(semaphore.capacity)
                if position not in occupied_slots
            )
            if not semaphore.acquire(selected["id"]):
                raise AssertionError("A gate permit became unavailable during dispatch.")
            record = self._stage_record(selected, "BOARDING")
            record["waiting_time"] += max(
                0.0, clock - (record["ready_since"] if record["ready_since"] is not None else clock)
            )
            record["ready_since"] = None
            record["status"] = "MOVING_TO_GATE"
            record["service_order"] = (
                1
                + sum(
                    1
                    for item in self.state["passengers"]
                    if self._stage_record(item, "BOARDING")["service_order"] is not None
                )
            )
            selected["assigned_gate"] = gate_id
            selected["gate_slot_position"] = slot_position
            self.gate_timers[gate_id][selected["id"]] = None
            self._move_passenger(
                selected,
                airport_point("gateProcessing", slot_position, lane=gate_id),
                "MOVING_TO_GATE",
                gate_id + " boarding",
                gate_id,
            )
            self.state["selected_entity_id"] = selected["id"]
            self._log(
                "PERMIT_ACQUIRED",
                f"{selected['id']} acquired a boarding permit at its category gate {gate_id}.",
                selected["id"],
                gate_id,
            )
        completed = sum(
            1
            for passenger in self.state["passengers"]
            if self._stage_record(passenger, "BOARDING")["status"] == "COMPLETED"
        )
        self.state["resources"]["gates"] = [
            {"id": gate_id, **semaphore.snapshot()}
            for gate_id, semaphore in self.gate_semaphores.items()
        ]
        for semaphore in self.gate_semaphores.values():
            semaphore.assert_invariant()
        self._set_progress(completed, self.state["capacity"])
        if (
            completed == self.state["capacity"]
            and all(not semaphore.active_ids for semaphore in self.gate_semaphores.values())
            and all(passenger["movement_state"] == "idle" for passenger in self.state["passengers"])
        ):
            self._complete_stage("Every eligible passenger boarded and all gate permits were released.")

    def _tick_baggage(self, seconds):
        self.baggage_produce_clock += seconds
        self.baggage_consume_clock += seconds
        bags = self.state["bags"]
        demo = self.state["baggage_demo"]
        demo["producer_state"] = "READY"
        demo["consumer_state"] = "READY"
        demo["mutex_owner"] = self.baggage_buffer.snapshot()["mutex_owner"]
        demo["waiting_processes"] = []
        if self.baggage_producer_active_id is not None:
            demo["producer_state"] = "RUNNING"
            demo["active_bag_id"] = self.baggage_producer_active_id
        if self.baggage_consumer_active_id is not None:
            demo["consumer_state"] = "RUNNING"
            demo["active_bag_id"] = self.baggage_consumer_active_id
        loaded = sum(1 for bag in bags if bag["status"] == "LOADED")
        if self.baggage_producer_active_id is not None:
            produced_bag = next(
                item
                for item in bags
                if item["id"] == self.baggage_producer_active_id
            )
            if produced_bag["movement_state"] == "idle":
                self.baggage_producer_active_id = None
        if self.baggage_consumer_active_id is not None:
            bag = next(
                item
                for item in bags
                if item["id"] == self.baggage_consumer_active_id
            )
            if bag["status"] == "LOADING" and bag["movement_state"] == "idle":
                bag["status"] = "LOADED"
                bag["lifecycle"] = "COMPLETED"
                bag["visible"] = False
                self._log(
                    "BAG_LOADED",
                    f"{bag['id']} was delivered to the assigned aircraft.",
                    bag["id"],
                    "AIRCRAFT",
                )
                self.baggage_consumer_active_id = None

        if (
            self.baggage_produce_clock >= 0.28
            and self.baggage_producer_active_id is None
        ):
            self.baggage_produce_clock = 0.0
            bag = next((item for item in bags if item["status"] == "CREATED"), None)
            if bag is not None:
                bag["lifecycle"] = "WAITING_FOR_BUFFER"
                bag["status"] = "CREATED"
                demo["producer_state"] = "RUNNING"
                demo["active_bag_id"] = bag["id"]
                self._log(
                    "PRODUCER_REQUEST",
                    f"Producer {demo['active_bag_id']} requested an empty-slot permit.",
                    bag["id"],
                    "BELT",
                )
                occupied_slots = {
                    item["buffer_position"]
                    for item in bags
                    if item["status"] == "IN_BUFFER"
                }
                available_slot = next(
                    (
                        position
                        for position in range(self.baggage_buffer.capacity)
                        if position not in occupied_slots
                    ),
                    None,
                )
                if not self.baggage_buffer.produce(bag["id"]):
                    bag["lifecycle"] = "WAITING_FOR_BUFFER"
                    demo["producer_state"] = "WAITING"
                    demo["waiting_processes"] = ["PRODUCER"]
                    self._log(
                        "PRODUCER_BLOCKED",
                        "Belt buffer is full; loader waits for an empty-slot permit.",
                        bag["id"],
                        "BELT",
                    )
                else:
                    if available_slot is None:
                        raise AssertionError("Buffer accepted a bag without an available belt slot.")
                    demo["mutex_owner"] = "producer"
                    bag["status"] = "IN_BUFFER"
                    bag["lifecycle"] = "AVAILABLE_FOR_CONSUMPTION"
                    bag["producer_id"] = "S-LOADER-01"
                    bag["buffer_position"] = available_slot
                    bag["x"], bag["y"] = airport_point("baggageLoader")
                    bag["target_x"], bag["target_y"] = airport_point(
                        "baggageBelt", available_slot
                    )
                    bag["movement_state"] = "belt_moving"
                    bag["visible"] = True
                    self.baggage_producer_active_id = bag["id"]
                    demo["mutex_owner"] = None
                    demo["producer_state"] = "RUNNING"
                    self._log(
                        "BAG_PRODUCED",
                        f"Producer acquired mutex; {bag['id']} inserted in slot {available_slot + 1}; occupancy is "
                        f"{self.baggage_buffer.snapshot()['occupancy']}/{self.baggage_buffer.capacity}.",
                        bag["id"],
                        "BELT",
                    )

        if (
            self.baggage_consume_clock >= 0.42
            and self.baggage_consumer_active_id is None
        ):
            self.baggage_consume_clock = 0.0
            first_bag_id = (
                self.baggage_buffer.items[0]
                if self.baggage_buffer.items
                else None
            )
            first_bag = next(
                (item for item in bags if item["id"] == first_bag_id),
                None,
            )
            bag_id = (
                self.baggage_buffer.consume()
                if first_bag is not None and first_bag["movement_state"] == "idle"
                else None
            )
            if bag_id is None:
                if loaded < len(bags):
                    demo["consumer_state"] = "WAITING"
                    demo["waiting_processes"].append("CONSUMER")
                    self._log(
                        "CONSUMER_BLOCKED",
                        "Handler waits for an available item permit and a bag to reach its belt slot.",
                        resource_id="BELT",
                    )
            else:
                bag = next(item for item in bags if item["id"] == bag_id)
                bag["status"] = "LOADING"
                bag["lifecycle"] = "MOVING_TO_DESTINATION"
                bag["consumer_id"] = "S-HANDLER-01"
                bag["buffer_position"] = None
                bag["target_x"], bag["target_y"] = airport_point("baggageLoad")
                bag["movement_state"] = "belt_moving"
                self.baggage_consumer_active_id = bag_id
                demo["consumer_state"] = "RUNNING"
                demo["mutex_owner"] = None
                demo["active_bag_id"] = bag_id
                self._log(
                    "BAG_CONSUMED",
                    f"Consumer acquired mutex and item permit; {bag_id} removed from buffer; "
                    f"occupancy is {self.baggage_buffer.snapshot()['occupancy']}/{self.baggage_buffer.capacity}.",
                    bag_id,
                    "BELT",
                )

        loaded = sum(1 for bag in bags if bag["status"] == "LOADED")
        self.baggage_buffer.assert_invariant()
        self.state["resources"]["baggage_buffer"] = self.baggage_buffer.snapshot()
        if self.state["active_stage"] == "BAGGAGE":
            self._set_progress(loaded, len(bags))
        if (
            self.state["active_stage"] == "BAGGAGE"
            and loaded == len(bags)
            and not self.baggage_buffer.items
            and self.baggage_consumer_active_id is None
        ):
            demo["producer_state"] = "COMPLETED"
            demo["consumer_state"] = "COMPLETED"
            demo["active_bag_id"] = None
            self._complete_stage("Every produced bag is loaded and the bounded buffer is empty.")

    def _tick_flight_board(self):
        events = self.state["race_events"]
        race_demo = self.state["race_demo"]
        while (
            self.state["race_event_index"] < len(events)
            and events[self.state["race_event_index"]]["at"]
            <= self.state["stage_clock"] + EPSILON
        ):
            event = events[self.state["race_event_index"]]
            self.state["race_event_index"] += 1
            if event["type"] == "LOCK_ACQUIRED":
                if self.board_mutex.acquire(event["staff"]):
                    self.state["resources"]["flight_board_mutex_owner"] = event["staff"]
                    race_demo["mutex_owner"] = event["staff"]
                    race_demo["phase"] = "MUTEX"
                    race_demo["waiting_processes"] = [
                        staff for staff in race_demo["processes"] if staff != event["staff"]
                    ]
            elif event["type"] == "LOCK_RELEASED":
                self.board_mutex.release(event["staff"])
                self.state["resources"]["flight_board_mutex_owner"] = None
                race_demo["mutex_owner"] = None
            if event["type"] in ("BOARD_WRITE", "RACE_LOST_UPDATE"):
                race_demo["previous_value"] = (
                    race_demo["updated_value"]
                    if event["lock"] == "ON"
                    else event["value"]
                )
                self.state["flight_board"]["G1"] = event["value"]
                race_demo["updated_value"] = event["value"]
            if event["type"] == "RACE_LOST_UPDATE":
                race_demo["lost_update"] = True
                race_demo["actual_result"] = event["value"]
            process = race_demo["processes"].get(event["staff"])
            if process:
                if event["type"] in ("BOARD_READ",):
                    process["state"] = "RUNNING"
                    process["operation"] = "READ"
                elif event["type"] in ("BOARD_WRITE", "RACE_LOST_UPDATE"):
                    process["state"] = (
                        "COMPLETED"
                        if event["lock"] == "ON" or event["type"] == "RACE_LOST_UPDATE"
                        else "RUNNING"
                    )
                    process["operation"] = "WRITE"
                elif event["type"] == "LOCK_ACQUIRED":
                    process["state"] = "RUNNING"
                    process["operation"] = "CRITICAL SECTION"
                elif event["type"] == "LOCK_RELEASED":
                    process["state"] = "COMPLETED"
                    process["operation"] = "LOCK RELEASED"
            self._log(
                event["type"],
                event["message"],
                event["staff"],
                "FLIGHT_BOARD",
                event["lock"],
            )
        planned = len(events)
        completed = self.state["race_event_index"]
        self._set_progress(completed, planned)
        if completed == planned and self.board_mutex.owner is None:
            self._complete_stage("Lock OFF reproduced a lost update; Lock ON serialized both writes.")

    def _tick_runway(self, seconds):
        self._maybe_spawn_random_aircraft()
        if self.runway_active_id is None:
            ready = [
                aircraft
                for aircraft in self.state["aircraft"]
                if aircraft["status"] in ("SCHEDULED", "WAITING_RUNWAY")
            ]
            for aircraft in ready:
                wait = self.state["simulation_clock"] - aircraft["requested_time"]
                if aircraft["aircraft_type"] == "CARGO":
                    aircraft["effective_priority"] = max(
                        1, aircraft["priority"] - int(max(0.0, wait) // 5.0)
                    )
            selected = min(
                ready,
                key=lambda aircraft: (
                    aircraft["effective_priority"],
                    aircraft["requested_time"],
                    aircraft["id"],
                ),
                default=None,
            )
            if selected is not None:
                self.runway_active_id = selected["id"]
                selected["status"] = "TAXIING"
                selected["movement_state"] = "taxiing"
                selected["target_x"], selected["target_y"] = RUNWAY_PATH[0]
                selected["path_index"] = 0
                self.runway_phase = "TAXIING"
                self.runway_timer = 0.8
                self.state["selected_entity_id"] = selected["id"]
                self.state["current_selection_reason"] = (
                    f"{selected['aircraft_type'].title()} selected at effective priority "
                    f"{selected['effective_priority']}; one aircraft may own the runway."
                )
                self._log(
                    "AIRCRAFT_DISPATCH",
                    f"{selected['id']} began taxiing toward the runway.",
                    selected["id"],
                    "RUNWAY",
                    self.state["current_selection_reason"],
                )
        if self.runway_active_id is not None:
            aircraft = self._aircraft(self.runway_active_id)
            self.runway_timer -= seconds
            if self.runway_phase == "TAXIING" and self.runway_timer <= EPSILON:
                if not self.runway_mutex.acquire(aircraft["id"]):
                    raise AssertionError("Runway mutex was unexpectedly busy.")
                aircraft["status"] = "TAKEOFF_ROLL"
                aircraft["mutex_state"] = "LOCKED"
                self.state["resources"]["runway_mutex_owner"] = aircraft["id"]
                self.runway_phase = "TAKEOFF_ROLL"
                self.runway_timer = 1.15
                aircraft["movement_state"] = "takeoff"
                aircraft["target_x"], aircraft["target_y"] = RUNWAY_PATH[1]
                self._log(
                    "RUNWAY_LOCK_ACQUIRED",
                    f"{aircraft['id']} acquired the runway mutex and began takeoff roll.",
                    aircraft["id"],
                    "RUNWAY",
                    "Takeoff roll is a non-preemptible safe segment.",
                )
            elif self.runway_phase == "TAKEOFF_ROLL" and self.runway_timer <= EPSILON:
                aircraft["status"] = "DEPARTED"
                aircraft["movement_state"] = "departed"
                aircraft["target_x"], aircraft["target_y"] = RUNWAY_PATH[-1]
                aircraft["visible"] = False
                aircraft["mutex_state"] = "UNLOCKED"
                self.runway_mutex.release(aircraft["id"])
                self.state["resources"]["runway_mutex_owner"] = None
                self._log(
                    "TAKEOFF",
                    f"{aircraft['id']} completed takeoff and departed.",
                    aircraft["id"],
                    "RUNWAY",
                )
                self.runway_active_id = None
                self.runway_phase = ""
                self.runway_timer = 0.0
        departed = sum(
            1 for aircraft in self.state["aircraft"] if aircraft["status"] == "DEPARTED"
        )
        planned = len(self.state["aircraft"])
        self._set_progress(departed, planned)
        if (
            planned > 0
            and departed == planned
            and self.runway_active_id is None
            and self.runway_mutex.owner is None
        ):
            self._complete_stage("All aircraft departed; the runway mutex is released.")
            self.state["trial_status"] = "FINAL_COMPLETE"
            self.state["stage_progress"] = 100.0
            self._log("TRIAL_COMPLETED", "The full airport trial completed successfully.")

    def _maybe_spawn_random_aircraft(self):
        at = self.state.get("random_spawn_at")
        if (
            self.state["random_events"]
            and at is not None
            and self.state["simulation_clock"] >= at
            and self.state["active_stage"] == "RUNWAY"
        ):
            aircraft_type = self.random.choice(("CARGO", "EMERGENCY", "MEDICAL"))
            aircraft = self._create_aircraft(aircraft_type, "WAITING_RUNWAY")
            self.state["aircraft"].append(aircraft)
            self.state["random_spawn_at"] = None
            self._log(
                "RANDOM_AIRCRAFT_SPAWNED",
                f"Seeded random event created {aircraft_type.lower()} aircraft {aircraft['id']}.",
                aircraft["id"],
                "RUNWAY_QUEUE",
            )

    def _set_progress(self, completed, planned):
        self.state["stage_work"] = {
            "planned_units": planned,
            "completed_units": completed,
        }
        if planned <= 0:
            self.state["stage_progress"] = 0.0
        elif completed >= planned:
            self.state["stage_progress"] = 99.0
        else:
            self.state["stage_progress"] = min(
                99.0, round(completed / planned * 100.0, 1)
            )

    def _complete_stage(self, reason):
        if self.state["trial_status"] != "RUNNING":
            return
        stage = self.state["active_stage"]
        self.state["stage_progress"] = 100.0
        self.state["trial_status"] = "CHECKPOINT"
        if stage not in self.state["completed_stages"]:
            self.state["completed_stages"].append(stage)
        self.state["current_selection_reason"] = reason
        self._log("STAGE_COMPLETED", reason, reason=stage)

    def pause(self):
        with self.lock:
            if self.state["trial_status"] != "RUNNING":
                raise ValueError("Pause is available only while a stage is running.")
            self.state["trial_status"] = "PAUSED"
            self.state["last_poll"] = time.monotonic()
            self._log("TRIAL_PAUSED", "Simulation paused; all engine state is preserved.")
            return self.snapshot()

    def resume(self):
        with self.lock:
            if self.state["trial_status"] != "PAUSED":
                raise ValueError("Resume is available only while the simulation is paused.")
            self.state["trial_status"] = "RUNNING"
            self.state["last_poll"] = time.monotonic()
            self._log("TRIAL_RESUMED", "Simulation resumed from the exact paused state.")
            return self.snapshot()

    def step_forward(self):
        with self.lock:
            if self.state["trial_status"] != "PAUSED":
                raise ValueError("Step Forward is available only while the simulation is paused.")
            if self.state["active_stage"] == "ARRIVAL_CHECKIN":
                event_types = {
                    "PASSENGER_MOVED",
                    "PROCESSING_STARTED",
                    "PROCESSING_COMPLETED",
                    "QUANTUM_EXPIRE",
                    "PREEMPT",
                    "DISPATCH",
                    "STAGE_COMPLETED",
                }
            else:
                event_types = {
                    "STAGE_COMPLETED",
                    "PASSENGER_MOVED",
                    "SECURITY_DISPATCH",
                    "SECURITY_STARTED",
                    "SECURITY_CLEARED",
                    "PERMIT_ACQUIRED",
                    "BOARDING_STARTED",
                    "PERMIT_RELEASED",
                    "BAG_PRODUCED",
                    "SERVICE_START",
                    "SERVICE_COMPLETE",
                    "BAG_LOADED",
                    "LOCK_ACQUIRED",
                    "LOCK_RELEASED",
                    "BOARD_WRITE",
                    "RACE_LOST_UPDATE",
                    "AIRCRAFT_DISPATCH",
                    "RUNWAY_LOCK_ACQUIRED",
                    "TAKEOFF",
                }
            self.state["trial_status"] = "RUNNING"
            self.state["last_poll"] = time.monotonic()
            starting_event_id = self.event_counter
            for _ in range(500):
                self.advance(0.1)
                emitted = [
                    event
                    for event in self.state["event_log"]
                    if event["event_id"] > starting_event_id
                ]
                if any(event["event_type"] in event_types for event in emitted):
                    break
                if self.state["trial_status"] != "RUNNING":
                    break
            if self.state["trial_status"] == "RUNNING":
                self.state["trial_status"] = "PAUSED"
            self.state["last_poll"] = time.monotonic()
            if self.event_counter == starting_event_id:
                raise ValueError("No simulation event is available to advance to.")
            return self.snapshot()

    def continue_stage(self):
        with self.lock:
            if self.state["trial_status"] != "CHECKPOINT":
                raise ValueError("Continue is available only after the backend completes a stage.")
            next_index = self.state["active_stage_index"] + 1
            if next_index >= len(STAGES):
                raise ValueError("The final stage is already complete.")
            self.state["active_stage_index"] = next_index
            self.state["active_stage"] = STAGES[next_index]["id"]
            self.state["stage_clock"] = 0.0
            self.state["stage_progress"] = 0.0
            self.state["trial_status"] = "RUNNING"
            self.state["last_poll"] = time.monotonic()
            self.state["selected_entity_id"] = None
            self._prepare_stage(STAGES[next_index]["id"])
            self._log(
                "STAGE_CONTINUED",
                f"Continued to stage {next_index + 1}: {STAGES[next_index]['name']}.",
            )
            return self.snapshot()

    def _prepare_stage(self, stage_id):
        for passenger in self.state["passengers"]:
            passenger["current_stage"] = stage_id
            if stage_id == "SECURITY":
                passenger["stage_records"][stage_id]["status"] = "WAITING"
                passenger["stage_records"][stage_id]["ready_since"] = self.state["simulation_clock"]
                passenger["status"] = "WAITING_QUEUE_FOR_SECURITY"
                passenger["current_queue"] = "Exterior Waiting Queue"
                passenger["target_x"], passenger["target_y"] = self._exterior_wait_point(passenger)
                passenger["movement_state"] = "idle"
                passenger["security_queue_position"] = None
            elif stage_id == "BOARDING":
                passenger["stage_records"][stage_id]["status"] = "WAITING"
                passenger["stage_records"][stage_id]["ready_since"] = self.state["simulation_clock"]
                passenger["status"] = "WAITING_FOR_GATE_IN_CATEGORY"
                passenger["current_queue"] = (
                    passenger["passenger_class"].title() + " Step 02 section"
                )
                passenger["gate_queue_position"] = None
                passenger["assigned_gate"] = None
        if stage_id == "SECURITY":
            self.state["resources"]["security_lanes"] = {
                lane: 0 for lane in ("CREW", "BUSINESS", "ECONOMY")
            }
            for passenger in self.state["passengers"]:
                self._log(
                    "LANE_JOIN",
                    f"{passenger['id']} is waiting outside for {passenger['passenger_class'].title()} security.",
                    passenger["id"],
                    passenger["passenger_class"],
                )
            self._log(
                "BAGGAGE_READY",
                "Baggage processing starts in parallel with security and boarding.",
            )
            self.security_active = None
            self.state["stage_work"] = {
                "planned_units": self.state["capacity"],
                "completed_units": 0,
            }
        elif stage_id == "BOARDING":
            self.gate_semaphores = {
                f"G{index}": CountingSemaphore(self.state["gate_capacity"])
                for index in range(1, 4)
            }
            self.gate_timers = {gate_id: {} for gate_id in self.gate_semaphores}
            self.state["resources"]["gates"] = []
            self.state["stage_work"] = {
                "planned_units": self.state["capacity"],
                "completed_units": 0,
            }
        elif stage_id == "BAGGAGE":
            self.state["resources"]["baggage_buffer"] = self.baggage_buffer.snapshot()
            self.state["baggage_demo"] = {
                "producer_state": "READY",
                "consumer_state": "READY",
                "mutex_owner": None,
                "waiting_processes": [],
                "active_bag_id": None,
            }
            self.state["stage_work"] = {
                "planned_units": self.state["capacity"],
                "completed_units": sum(
                    1 for bag in self.state["bags"] if bag["status"] == "LOADED"
                ),
            }
        elif stage_id == "FLIGHT_BOARD":
            self.state["race_events"] = build_demo_events()
            self.state["race_event_index"] = 0
            self.state["flight_board"] = {"G1": "10:30", "G2": "10:45", "G3": "11:00"}
            self.board_mutex = Mutex()
            self.state["resources"]["flight_board_mutex_owner"] = None
            self.state["race_demo"] = {
                "phase": "RACE",
                "mutex_owner": None,
                "waiting_processes": [],
                "processes": {
                    "Staff A": {"state": "READY", "operation": "Waiting", "field": "G1"},
                    "Staff B": {"state": "READY", "operation": "Waiting", "field": "G1"},
                },
                "previous_value": "10:30",
                "updated_value": "10:30",
                "expected_result": "11:20",
                "actual_result": "10:50",
                "lost_update": False,
            }
            self.state["stage_work"] = {
                "planned_units": len(self.state["race_events"]),
                "completed_units": 0,
            }
        elif stage_id == "RUNWAY":
            self.state["stage_work"] = {
                "planned_units": len(self.state["aircraft"]),
                "completed_units": 0,
            }
            if self.state["random_events"] and self.state["random_spawn_at"] is None:
                self.state["random_spawn_at"] = round(
                    self.state["simulation_clock"] + self.random.uniform(2.0, 4.0), 2
                )

    def restart(self):
        with self.lock:
            self._reset_state()
            return self.snapshot()

    def set_speed(self, speed):
        with self.lock:
            try:
                value = float(speed)
            except (TypeError, ValueError):
                raise ValueError("Choose a supported simulation speed.") from None
            if value not in (0.5, 1.0, 2.0, 4.0):
                raise ValueError("Choose a supported simulation speed.")
            self.state["speed"] = value
            return self.snapshot()

    def spawn_aircraft(self, aircraft_type):
        with self.lock:
            if self.state["trial_status"] not in ("RUNNING", "PAUSED"):
                raise ValueError("Aircraft can be spawned only during an active trial.")
            normalized = str(aircraft_type).upper()
            aliases = {"EMERGENCY_MEDICAL": "MEDICAL", "CARGO": "CARGO", "EMERGENCY": "EMERGENCY", "MEDICAL": "MEDICAL"}
            if normalized not in aliases:
                raise ValueError("Choose Cargo, Emergency, or Medical.")
            aircraft_type = aliases[normalized]
            aircraft = self._create_aircraft(aircraft_type, "WAITING_RUNWAY")
            self.state["aircraft"].append(aircraft)
            if self.state["active_stage"] == "RUNWAY":
                self.state["stage_work"]["planned_units"] += 1
            self._log(
                "MANUAL_AIRCRAFT_SPAWNED",
                f"Manually spawned {aircraft_type.lower()} aircraft {aircraft['id']}; it joined the runway scheduler.",
                aircraft["id"],
                "RUNWAY_QUEUE",
                "Manual and random aircraft use the same priority queue and runway mutex.",
            )
            return self.snapshot()

    def select_entity(self, entity_id):
        with self.lock:
            if not any(
                entity["id"] == entity_id
                for entity in (
                    self.state["passengers"]
                    + self.state["staff"]
                    + self.state["aircraft"]
                    + self.state["bags"]
                )
            ):
                raise ValueError("That entity is not part of the current trial.")
            self.state["selected_entity_id"] = entity_id
            return self.snapshot()

    def _passenger(self, passenger_id):
        return next(
            passenger
            for passenger in self.state["passengers"]
            if passenger["id"] == passenger_id
        )

    def _aircraft(self, aircraft_id):
        return next(
            aircraft
            for aircraft in self.state["aircraft"]
            if aircraft["id"] == aircraft_id
        )

    def _current_passenger_rows(self):
        stage_id = self.state["active_stage"]
        rows = []
        queue_positions = {}
        if stage_id == "ARRIVAL_CHECKIN":
            ready = [
                passenger
                for passenger in self.state["passengers"]
                if passenger["stage_records"][stage_id]["status"] == "WAITING"
                and passenger["movement_state"] == "idle"
                and passenger["status"] == "WAITING_FOR_CHECKIN"
                and passenger["arrival_time"] <= self.state["simulation_clock"] + EPSILON
            ]
            selector = ALGORITHMS[self.state["algorithm_name"]]
            position = 1
            while ready:
                selected = selector(ready, self.state["simulation_clock"])
                if selected is None:
                    break
                ready.remove(selected)
                queue_positions[selected["id"]] = (
                    f"{selected['checkin_queue_counter']}-{position}"
                )
                position += 1
        for passenger in self.state["passengers"]:
            record = passenger["stage_records"].get(stage_id)
            if record is None:
                if stage_id == "BAGGAGE":
                    status = "Loaded" if any(
                        bag["owner_passenger_id"] == passenger["id"]
                        and bag["status"] == "LOADED"
                        for bag in self.state["bags"]
                    ) else "Waiting"
                elif stage_id == "FLIGHT_BOARD":
                    status = "Board updating"
                elif stage_id == "RUNWAY":
                    status = "On board"
                else:
                    status = "Waiting"
                record = {}
            else:
                status = record.get("status", "NEW")
            status_labels = {
                "SCHEDULED": "Scheduled",
                "NEW": "Scheduled",
                "ARRIVAL_LINE": "Outside Arrival Line",
                "MOVING_TO_ENTRANCE": "Moving to Entrance",
                "WAITING_AT_ENTRANCE": "At Entrance Gate",
                "ADMITTED_TO_STEP_01": "Admitted to Step 01",
                "MOVING_TO_EXTERIOR_WAITING_QUEUE": "Moving to Waiting Queue",
                "WAITING_AFTER_STEP_01": "Exterior Waiting Queue",
                "WAITING": "Waiting",
                "CURRENTLY_SERVING": "Currently Serving",
                "CHECKIN_PROCESSING": "Currently Serving",
                "MOVING_TO_CHECKIN": "Moving to Counter",
                "MOVING_TO_CHECKIN_QUEUE": "Moving to Check-in",
                "MOVING_TO_SECURITY": "Moving to Security",
                "SECURITY_PROCESSING": "Screening",
                "MOVING_TO_GATE": "Moving to Gate",
                "BOARDING": "Boarding",
                "COMPLETED": "Completed",
                "BLOCKED": "Blocked",
            }
            if stage_id == "ARRIVAL_CHECKIN":
                status_labels.update(
                    {
                        "ARRIVAL_LINE": "Outside Arrival Line",
                        "MOVING_TO_ENTRANCE": "Moving to Entrance",
                        "WAITING_AT_ENTRANCE": "At Entrance Gate",
                        "MOVING_TO_EXTERIOR_WAITING_QUEUE": "Moving to Waiting Queue",
                        "WAITING_AFTER_STEP_01": "Exterior Waiting Queue",
                        "ARRIVING": "Entering",
                        "WAITING_QUEUE_FOR_CHECKIN": "Exterior queue",
                        "WAITING_QUEUE_AFTER_CHECKIN": "Exterior queue",
                        "WAITING_FOR_CHECKIN": "Waiting at Check-in Queue",
                    }
                )
                status = passenger["status"]
            elif stage_id == "SECURITY":
                status_labels.update(
                    {
                        "WAITING_QUEUE_FOR_SECURITY": "Exterior queue",
                        "MOVING_TO_SECURITY_QUEUE": "Moving to Security",
                        "WAITING_FOR_SECURITY": "Waiting",
                        "SECURITY_COMPLETED": (
                            "Moving to Category Section"
                            if passenger["movement_state"] != "idle"
                            else "Waiting in Category Section"
                        ),
                    }
                )
                status = passenger["status"]
            elif stage_id == "BOARDING":
                status_labels.update(
                    {
                        "WAITING_FOR_GATE_IN_CATEGORY": "Waiting in Category Section",
                        "MOVING_TO_GATE": "Moving to Gate",
                        "COMPLETED": "Completed",
                    }
                )
                status = passenger["status"]
            if (
                passenger["status"] in (
                    "ARRIVAL_LINE",
                    "WAITING_QUEUE_FOR_CHECKIN",
                    "WAITING_QUEUE_FOR_SECURITY",
                    "WAITING_AFTER_STEP_01",
                )
                and passenger["id"] not in queue_positions
            ):
                queue_positions[passenger["id"]] = f"EXT{passenger['sequence'] + 1}"
            waiting = (
                record.get("waiting_time", 0.0)
                if record.get("status")
                in ("CURRENTLY_SERVING", "CHECKIN_PROCESSING", "COMPLETED", "WAITING")
                else None
            )
            if record.get("status") == "WAITING" and record.get("ready_since") is not None:
                waiting += max(0.0, self.state["simulation_clock"] - record["ready_since"])
            rows.append(
                {
                    "passenger_id": passenger["id"],
                    "passenger_class": passenger["passenger_class"],
                    "arrival_time": round(passenger["arrival_time"], 2),
                    "waiting_time": round(waiting, 2) if waiting is not None else None,
                    "service_order": record.get("service_order"),
                    "service_status": status_labels.get(status, status),
                    "queue_position": queue_positions.get(passenger["id"]),
                    "service_start_time": record.get("service_start_time"),
                    "service_completion_time": record.get("service_completion_time"),
                    "x": round(passenger["x"], 1),
                    "y": round(passenger["y"], 1),
                    "target_x": round(passenger["target_x"], 1),
                    "target_y": round(passenger["target_y"], 1),
                    "movement_state": passenger["movement_state"],
                    "movement": movement_instruction(passenger),
                    "outfit": passenger["outfit"],
                    "current_queue": passenger["current_queue"],
                    "assigned_counter": passenger["assigned_counter"],
                    "assigned_resource": passenger.get("assigned_resource"),
                    "assigned_gate": passenger["assigned_gate"],
                    "burst_time": passenger["burst_time"],
                    "remaining_time": round(passenger["remaining_time"], 2),
                    "priority": passenger["priority"],
                    "effective_priority": passenger["effective_priority"],
                }
            )
        return rows

    def snapshot(self):
        with self.lock:
            stage = STAGES[self.state["active_stage_index"]]
            passengers = self.state["passengers"]
            bags = self.state["bags"]
            if bags and all(
                bag["status"] == "LOADED" or bag["lifecycle"] == "COMPLETED"
                for bag in bags
            ):
                self.state["baggage_demo"]["producer_state"] = "COMPLETED"
                self.state["baggage_demo"]["consumer_state"] = "COMPLETED"
                self.state["baggage_demo"]["active_bag_id"] = None
            produced_count = len(bags)
            inserted_count = sum(
                1
                for bag in bags
                if bag["status"] in ("IN_BUFFER", "LOADING", "LOADED")
                or bag["lifecycle"] in ("REMOVED_FROM_BUFFER", "MOVING_TO_DESTINATION", "COMPLETED")
            )
            consumed_count = sum(
                1 for bag in bags
                if bag["status"] in ("LOADING", "LOADED")
                or bag["lifecycle"] in ("MOVING_TO_DESTINATION", "COMPLETED")
            )
            completed_count = sum(
                1 for bag in bags
                if bag["status"] == "LOADED" or bag["lifecycle"] == "COMPLETED"
            )
            waiting_count = sum(
                1 for bag in bags
                if bag["lifecycle"] in ("WAITING_FOR_BUFFER",)
            )
            passenger_baggage = [
                {
                    "passenger_id": passenger["id"],
                    "generated": sum(
                        1 for bag in bags
                        if bag["owner_passenger_id"] == passenger["id"]
                    ),
                    "buffered": sum(
                        1 for bag in bags
                        if bag["owner_passenger_id"] == passenger["id"]
                        and bag["status"] == "IN_BUFFER"
                    ),
                    "consumed": sum(
                        1 for bag in bags
                        if bag["owner_passenger_id"] == passenger["id"]
                        and bag["status"] in ("LOADING", "LOADED")
                    ),
                    "completed": sum(
                        1 for bag in bags
                        if bag["owner_passenger_id"] == passenger["id"]
                        and bag["status"] == "LOADED"
                    ),
                }
                for passenger in passengers
            ]
            baggage_summary = {
                "produced": produced_count,
                "inserted": inserted_count,
                "consumed": consumed_count,
                "completed": completed_count,
                "waiting": waiting_count,
                "inside_buffer": len(self.baggage_buffer.items),
                "associated_with_passengers": len({
                    bag["owner_passenger_id"] for bag in bags
                    if bag.get("owner_passenger_id")
                }),
                "passengers": passenger_baggage,
            }
            if stage["id"] in self._stage_keys:
                completed_count = sum(
                    1
                    for passenger in passengers
                    if passenger["stage_records"][stage["id"]]["status"] == "COMPLETED"
                )
            elif stage["id"] == "BAGGAGE":
                completed_count = sum(
                    1 for bag in self.state["bags"] if bag["status"] == "LOADED"
                )
            elif stage["id"] == "FLIGHT_BOARD":
                completed_count = self.state["race_event_index"]
            elif stage["id"] == "RUNWAY":
                completed_count = sum(
                    1
                    for aircraft in self.state["aircraft"]
                    if aircraft["status"] == "DEPARTED"
                )
            else:
                completed_count = 0
            current = None
            selected_id = self.state["selected_entity_id"]
            if selected_id:
                current = next(
                    (
                        copy.deepcopy(entity)
                        for entity in (
                            passengers
                            + self.state["staff"]
                            + self.state["aircraft"]
                            + self.state["bags"]
                        )
                        if entity["id"] == selected_id
                    ),
                    None,
                )
            return {
                "trial_id": self.state["trial_id"],
                "trial_status": self.state["trial_status"],
                "active_stage": stage["id"],
                "active_stage_index": self.state["active_stage_index"],
                "stage": copy.deepcopy(stage),
                "stage_progress": round(self.state["stage_progress"], 1),
                "stage_clock": round(self.state["stage_clock"], 2),
                "simulation_clock": round(self.state["simulation_clock"], 2),
                "speed": self.state["speed"],
                "algorithm_name": self.state["algorithm_name"],
                "capacity": self.state["capacity"],
                "counter_count": self.state.get("counter_count", 1),
                "gate_capacity": self.state.get("gate_capacity", 1),
                "seed": self.state["seed"],
                "random_events": self.state["random_events"],
                "total_passengers": self.state["capacity"] if self.state["trial_id"] else 0,
                "spawned_count": sum(
                    1 for passenger in passengers
                ),
                "completed_count": completed_count,
                "passengers": self._current_passenger_rows(),
                "entities": [
                    {
                        "id": passenger["id"],
                        "kind": "passenger",
                        "passenger_class": passenger["passenger_class"],
                        "status": passenger["status"],
                        "visible": passenger.get("visible", True),
                        "x": round(passenger["x"], 1),
                        "y": round(passenger["y"], 1),
                        "target_x": round(passenger["target_x"], 1),
                        "target_y": round(passenger["target_y"], 1),
                        "movement_state": passenger["movement_state"],
                        "movement": movement_instruction(passenger),
                        "outfit": passenger["outfit"],
                    }
                    for passenger in passengers
                ]
                + [
                    {
                        "id": staff["id"],
                        "kind": "staff",
                        "role": staff["role"],
                        "x": staff["x"],
                        "y": staff["y"],
                        "outfit": {
                            "top_colour": staff["top_colour"],
                            "bottom_colour": staff["bottom_colour"],
                        },
                    }
                    for staff in self.state["staff"]
                ]
                + [
                    {
                        "id": aircraft["id"],
                        "kind": "aircraft",
                        "aircraft_type": aircraft["aircraft_type"],
                        "status": aircraft["status"],
                        "x": round(aircraft["x"], 1),
                        "y": round(aircraft["y"], 1),
                        "target_x": round(aircraft["target_x"], 1),
                        "target_y": round(aircraft["target_y"], 1),
                        "movement_state": aircraft["movement_state"],
                    }
                    for aircraft in self.state["aircraft"]
                ]
                + [
                    {
                        "id": bag["id"],
                        "kind": "bag",
                        "status": bag["status"],
                        "x": bag["x"],
                        "y": bag["y"],
                        "visible": bag["visible"],
                    }
                    for bag in self.state["bags"]
                    if bag["visible"]
                ],
                "bags": copy.deepcopy(self.state["bags"]),
                "aircraft": copy.deepcopy(self.state["aircraft"]),
                "selected_entity_id": selected_id,
                "selected_entity": current,
                "current_selection_reason": self.state["current_selection_reason"],
                "event_log": copy.deepcopy(self.state["event_log"][-80:]),
                "stage_work": copy.deepcopy(self.state["stage_work"]),
                "completed_stages": list(self.state["completed_stages"]),
                "resources": copy.deepcopy(self.state["resources"]),
                "flight_board": copy.deepcopy(self.state["flight_board"]),
                "baggage_demo": copy.deepcopy(self.state["baggage_demo"]),
                "race_demo": copy.deepcopy(self.state["race_demo"]),
                "baggage_summary": baggage_summary,
                "race_events": copy.deepcopy(self.state["race_events"]),
                "metrics": passenger_metrics(passengers, completed_only=False),
                "can_continue": self.state["trial_status"] == "CHECKPOINT"
                and self.state["active_stage_index"] < len(STAGES) - 1,
                "final_complete": self.state["trial_status"] == "FINAL_COMPLETE",
            }

    def compare_algorithms(self, capacity, seed=None):
        if isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= 20:
            raise ValueError("Passenger capacity must be between 1 and 20.")
        rng = random.Random(seed)
        workload = [
            {
                "sequence": index,
                "arrival_time": round(index * 0.18, 2),
                "service_time": round(rng.uniform(1.5, 4.0), 2),
                "priority": rng.randrange(0, 4),
            }
            for index in range(capacity)
        ]
        results = [
            run_schedule(workload, selector, name)
            for name, selector in ALGORITHMS.items()
        ]
        return {
            "capacity": capacity,
            "seed": seed,
            "results": results,
            "workload": workload,
            "note": "Every algorithm uses the same seeded arrivals and service times.",
        }
