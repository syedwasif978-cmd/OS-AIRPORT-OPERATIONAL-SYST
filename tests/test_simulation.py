import math
import unittest

from algorithms.fcfs import select_next as select_fcfs
from algorithms.aging import effective_priority
from airport_layout import MAP_HEIGHT, airport_point
from app import app as flask_app
import app as app_module
from navigation import plan_route, safe_standing_point, validate_route
from simulation import SECURITY_QUEUE_CAPACITY, SimulationEngine
from synchronization.counting_semaphore import CountingSemaphore
from synchronization.mutex import Mutex
from synchronization.producer_consumer import BoundedBuffer


class SchedulerTests(unittest.TestCase):
    def test_fcfs_uses_creation_order_for_equal_arrivals(self):
        jobs = [
            {"id": "later", "arrival_time": 2, "sequence": 3},
            {"id": "first", "arrival_time": 1, "sequence": 1},
            {"id": "tie", "arrival_time": 1, "sequence": 2},
        ]
        self.assertEqual(select_fcfs(jobs, 10)["id"], "first")
        self.assertEqual(select_fcfs(jobs[1:], 10)["id"], "first")

    def test_aging_improves_priority_over_time(self):
        self.assertEqual(effective_priority(2, 0, 5), 2)
        self.assertEqual(effective_priority(2, 10, 5), 0)


class SynchronizationTests(unittest.TestCase):
    def test_counting_semaphore_never_exceeds_capacity(self):
        semaphore = CountingSemaphore(2)
        self.assertTrue(semaphore.acquire("P001"))
        self.assertTrue(semaphore.acquire("P002"))
        self.assertFalse(semaphore.acquire("P003"))
        semaphore.assert_invariant()
        semaphore.release("P001")
        self.assertEqual(semaphore.snapshot()["available"], 1)

    def test_bounded_buffer_blocks_at_capacity_and_empty(self):
        buffer = BoundedBuffer(2)
        self.assertIsNone(buffer.consume())
        self.assertTrue(buffer.produce("B001"))
        self.assertTrue(buffer.produce("B002"))
        self.assertFalse(buffer.produce("B003"))
        self.assertEqual(buffer.snapshot()["empty_slots"], 0)
        self.assertEqual(buffer.snapshot()["available_items"], 2)
        self.assertEqual(buffer.consume(), "B001")
        self.assertTrue(buffer.produce("B003"))
        self.assertEqual(buffer.consume(), "B002")
        self.assertEqual(buffer.consume(), "B003")
        self.assertEqual(buffer.snapshot()["occupancy"], 0)
        self.assertEqual(buffer.snapshot()["empty_slots"], 2)
        self.assertEqual(buffer.snapshot()["available_items"], 0)
        self.assertIsNone(buffer.snapshot()["mutex_owner"])

    def test_mutex_rejects_an_invalid_release(self):
        mutex = Mutex()
        self.assertTrue(mutex.acquire("Staff A"))
        self.assertFalse(mutex.acquire("Staff B"))
        with self.assertRaises(ValueError):
            mutex.release("Staff B")
        mutex.release("Staff A")
        self.assertIsNone(mutex.owner)


class NavigationTests(unittest.TestCase):
    def test_map_routes_are_orthogonal_and_avoid_restricted_infrastructure(self):
        routes = (
            (
                airport_point("arrivalLine", 0),
                airport_point("entrance", 0),
            ),
            (
                airport_point("entrance", 0),
                airport_point("checkinCounter", 0),
            ),
            (
                airport_point("checkinCounter", 0),
                airport_point("exteriorWait", 0),
            ),
            (
                airport_point("exteriorWait", 0),
                airport_point("securityQueue", 0, lane="ECONOMY"),
            ),
            (
                airport_point("securityHolding", 0, lane="ECONOMY"),
                airport_point("gateProcessing", 0, lane="G3"),
            ),
        )

        for start, destination in routes:
            with self.subTest(start=start, destination=destination):
                route = plan_route(start, destination)
                self.assertEqual(route[0], start)
                self.assertEqual(route[-1], destination)
                self.assertGreaterEqual(len(route), 2)
                validate_route(route)

    def test_security_queue_positions_avoid_scanners_at_full_lane_capacity(self):
        for lane in ("CREW", "BUSINESS", "ECONOMY"):
            for index in range(SECURITY_QUEUE_CAPACITY):
                destination = airport_point("securityQueue", index, lane=lane)
                with self.subTest(lane=lane, index=index):
                    validate_route([destination])
                    validate_route(
                        plan_route(airport_point("exteriorWait", 0), destination)
                    )

    def test_conflicting_exterior_queue_slots_move_to_clear_unique_standing_points(self):
        blocked_slot = airport_point("exteriorWait", 19)
        reserved = [
            airport_point("exteriorWait", index)
            for index in range(20)
        ]
        safe_slot = safe_standing_point(
            blocked_slot,
            "exterior-waiting-area",
            reserved,
        )

        self.assertNotEqual(safe_slot, blocked_slot)
        self.assertTrue(validate_route([safe_slot]))
        validate_route(plan_route(airport_point("entrance"), safe_slot))

    def test_exterior_waiting_queue_positions_are_centered_and_neatly_spaced(self):
        engine = SimulationEngine()
        engine.start_trial(10, seed=13)
        passengers = engine.state["passengers"]
        points = []
        for position, passenger in enumerate(passengers):
            passenger["exterior_waiting_position"] = position
            point = engine._exterior_wait_point(passenger)
            points.append(point)
            validate_route([point])

        center_x = sum(point[0] for point in points) / len(points)
        center_y = sum(point[1] for point in points) / len(points)
        self.assertAlmostEqual(center_x, 602.5, delta=0.1)
        self.assertAlmostEqual(center_y, 0.85 * MAP_HEIGHT, delta=0.1)
        self.assertTrue(all(point[1] == points[0][1] for point in points))
        self.assertEqual(len(set(points)), len(points))
        self.assertEqual(
            [right[0] - left[0] for left, right in zip(points, points[1:])],
            [14.0] * (len(points) - 1),
        )

        engine.start_trial(20, seed=13)
        passengers = engine.state["passengers"]
        full_queue_points = []
        for position, passenger in enumerate(passengers):
            passenger["exterior_waiting_position"] = position
            point = engine._exterior_wait_point(passenger)
            full_queue_points.append(point)
            validate_route([point])
        self.assertEqual(len(set(full_queue_points)), 20)
        self.assertTrue(all(259 <= point[0] <= 946 for point in full_queue_points))
        self.assertTrue(all(438 <= point[1] <= 453 for point in full_queue_points))

    def test_passenger_movement_instruction_keeps_its_route_and_uses_walking_speed(self):
        engine = SimulationEngine()
        state = engine.start_trial(10, seed=13)
        state = engine.advance(0.1)
        passenger = engine.state["passengers"][0]
        original_route = list(passenger["movement_waypoints"])

        self.assertEqual(passenger["movement_state"], "walking")
        self.assertEqual(passenger["movement_speed"], 120.0)
        self.assertEqual(passenger["movement_waypoint_index"], 1)
        validate_route(original_route)

        engine.advance(0.2)
        self.assertEqual(passenger["movement_waypoints"], original_route)
        instruction = next(
            item
            for item in engine.snapshot()["passengers"]
            if item["passenger_id"] == passenger["id"]
        )["movement"]
        self.assertEqual(instruction["passenger_id"], passenger["id"])
        self.assertEqual(
            instruction["waypoints"],
            [list(point) for point in original_route],
        )
        self.assertIn(instruction["direction"], {"LEFT", "RIGHT", "UP", "DOWN"})
        self.assertEqual(instruction["status"], "walking")
        self.assertEqual(instruction["speed"], 120.0)


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.engine = SimulationEngine()

    def advance_to_checkpoint(self, max_advances=150):
        for _ in range(max_advances):
            state = self.engine.advance(5)
            if state["trial_status"] in ("CHECKPOINT", "FINAL_COMPLETE"):
                return state
        self.fail("Stage did not reach its completion checkpoint.")

    def test_capacity_validation_and_complete_passenger_table(self):
        for invalid in (0, 21, 101, True, 2.5):
            with self.subTest(capacity=invalid):
                with self.assertRaises(ValueError):
                    self.engine.start_trial(invalid)
        state = self.engine.start_trial(20, seed=13)
        self.assertEqual(len(state["passengers"]), 20)
        self.assertEqual(
            [row["passenger_id"] for row in state["passengers"]],
            [f"P{index:03d}" for index in range(1, 21)],
        )
        self.assertEqual(len({row["passenger_id"] for row in state["passengers"]}), 20)
        self.assertTrue(
            all(row["service_status"] == "Outside Arrival Line" for row in state["passengers"])
        )

    def test_airport_layout_converts_single_and_multiple_coordinate_pairs(self):
        self.assertEqual(airport_point("runwayEntry"), (930.0, 55.01))
        self.assertEqual(airport_point("aircraftBay", 2), (685.0, 86.45))
        self.assertEqual(airport_point("arrivalLine", 0), (180.0, 495.13))
        self.assertEqual(airport_point("arrivalLine", 99), (952.2, 495.13))
        self.assertEqual(
            airport_point("securityScanner", lane="CREW"),
            (320.0, 254.11),
        )
        self.assertEqual(
            airport_point("gateProcessing", 0, lane="G1"),
            (320.0, 172.9),
        )

    def test_checkin_waits_for_movement_and_processes_sequentially(self):
        state = self.engine.start_trial(3, seed=13)
        passengers = self.engine.state["passengers"]
        self.assertTrue(all(item["movement_state"] == "idle" for item in passengers))
        self.assertEqual(
            [(item["x"], item["y"]) for item in passengers],
            [airport_point("arrivalLine", index) for index in range(3)],
        )
        self.assertEqual(state["spawned_count"], 3)

        state = self.engine.advance(0.1)
        self.assertEqual(len(self.engine.active_services), 0)
        self.assertEqual(state["passengers"][0]["service_status"], "Moving to Entrance")
        self.assertEqual(self.engine.entrance_active_id, "P001")
        self.assertEqual(self.engine.entrance_semaphore.snapshot()["available"], 0)
        self.assertFalse(any(event["event_type"] == "PROCESSING_STARTED" for event in state["event_log"]))

        for _ in range(20):
            state = self.engine.advance(0.1)
            if self.engine.state["passengers"][0]["status"] == "MOVING_TO_CHECKIN":
                break
        else:
            self.fail("P001 did not reach the assigned check-in counter.")
        counter = state["resources"]["counters"][0]
        self.assertEqual(counter["occupant"], "P001")
        self.assertIsNone(state["passengers"][0]["service_start_time"])
        self.assertFalse(any(event["event_type"] == "PROCESSING_STARTED" for event in state["event_log"]))

        for _ in range(30):
            state = self.engine.advance(0.1)
            if self.engine.state["passengers"][0]["status"] == "CHECKIN_PROCESSING":
                break
        else:
            self.fail("Check-in processing did not start after P001 reached the counter.")
        self.assertEqual(state["passengers"][0]["service_status"], "Currently Serving")
        self.assertIsNotNone(state["passengers"][0]["service_start_time"])
        self.assertEqual(self.engine.entrance_active_id, "P001")
        self.assertEqual(self.engine.entrance_semaphore.snapshot()["available"], 0)
        self.assertEqual(state["passengers"][1]["service_status"], "Outside Arrival Line")

    def test_configured_counters_keep_single_entrance_pipeline(self):
        state = self.engine.start_trial(8, seed=13, counter_count=3)
        self.assertEqual(len(state["resources"]["counters"]), 3)
        for _ in range(150):
            state = self.engine.advance(5)
            self.assertLessEqual(len(self.engine.active_services), 1)
            self.assertLessEqual(
                sum(counter["occupant"] is not None for counter in state["resources"]["counters"]),
                1,
            )
            self.assertLessEqual(len(self.engine.entrance_semaphore.active_ids), 1)
            if state["trial_status"] == "CHECKPOINT":
                break
        self.assertEqual(state["trial_status"], "CHECKPOINT")
        self.assertEqual(state["completed_count"], 8)
        self.assertTrue(
            all(item["status"] == "WAITING_AFTER_STEP_01" for item in self.engine.state["passengers"])
        )

    def test_twenty_passengers_complete_checkin(self):
        self.engine.start_trial(20, seed=13)
        state = self.advance_to_checkpoint(max_advances=350)
        self.assertEqual(state["trial_status"], "CHECKPOINT")
        self.assertEqual(state["completed_count"], 20)
        self.assertEqual(len(state["resources"]["counters"]), 1)
        self.assertTrue(
            all(
                row["service_status"] == "Exterior Waiting Queue"
                for row in state["passengers"]
            )
        )
        queue_positions = [(row["x"], row["y"]) for row in state["passengers"]]
        self.assertEqual(len(set(queue_positions)), 20)
        for row in state["passengers"]:
            validate_route(row["movement"]["waypoints"])

    def test_checkpoint_is_backend_gated_and_pause_freezes_clock(self):
        state = self.engine.start_trial(1, seed=4)
        with self.assertRaises(ValueError):
            self.engine.continue_stage()
        state = self.engine.advance(0.7)
        self.assertLess(state["stage_progress"], 100)
        paused = self.engine.pause()
        clock = paused["simulation_clock"]
        self.engine.advance(3)
        self.assertEqual(self.engine.snapshot()["simulation_clock"], clock)
        self.engine.resume()
        state = self.advance_to_checkpoint()
        self.assertEqual(state["trial_status"], "CHECKPOINT")
        self.assertEqual(state["stage_progress"], 100.0)
        self.assertEqual(state["passengers"][0]["service_status"], "Exterior Waiting Queue")

    def test_pause_resume_and_restart_reset_passenger_and_resource_state(self):
        state = self.engine.start_trial(4, seed=18, gate_capacity=2)
        state = self.engine.advance(0.1)
        self.assertEqual(self.engine.entrance_active_id, "P001")
        paused = self.engine.pause()
        paused_clock = paused["simulation_clock"]
        passenger_position = (
            self.engine.state["passengers"][0]["x"],
            self.engine.state["passengers"][0]["y"],
        )
        self.engine.advance(1)
        self.assertEqual(self.engine.snapshot()["simulation_clock"], paused_clock)
        self.assertEqual(
            (self.engine.state["passengers"][0]["x"], self.engine.state["passengers"][0]["y"]),
            passenger_position,
        )
        self.engine.resume()
        self.engine.advance(0.1)
        self.assertGreater(self.engine.snapshot()["simulation_clock"], paused_clock)

        restarted = self.engine.restart()
        self.assertEqual(restarted["trial_status"], "SETUP")
        self.assertEqual(restarted["passengers"], [])
        self.assertIsNone(self.engine.entrance_active_id)
        self.assertEqual(self.engine.entrance_semaphore.snapshot()["available"], 1)
        self.assertEqual(self.engine.active_services, {})
        self.assertEqual(self.engine.gate_semaphores, {})
        self.assertEqual(self.engine.baggage_buffer.snapshot()["occupancy"], 0)
        self.assertEqual(restarted["event_log"], [])

    def test_baggage_pipeline_runs_in_parallel_with_security(self):
        state = self.engine.start_trial(20, seed=4)
        self.assertEqual(state["bags"], [])
        self.assertEqual(state["baggage_summary"]["produced"], 0)
        state = self.advance_to_checkpoint()
        self.assertEqual(state["active_stage"], "ARRIVAL_CHECKIN")
        self.engine.continue_stage()

        state = self.engine.advance(5)

        self.assertEqual(state["active_stage"], "SECURITY")
        self.assertLess(state["stage_progress"], 100.0)
        self.assertTrue(any(bag["status"] == "LOADED" for bag in state["bags"]))
        self.assertTrue(
            any(event["event_type"] == "BAG_LOADED" for event in state["event_log"])
        )
        buffer = state["resources"]["baggage_buffer"]
        self.assertEqual(buffer["empty_slots"] + buffer["occupancy"], buffer["capacity"])
        self.assertEqual(buffer["available_items"], buffer["occupancy"])
        self.assertEqual(len(buffer["items"]), len(set(buffer["items"])))
        bag_ids = [bag["id"] for bag in self.engine.state["bags"]]
        self.assertEqual(len(bag_ids), len(set(bag_ids)))
        self.assertEqual(
            set(buffer["items"]),
            {
                bag["id"]
                for bag in self.engine.state["bags"]
                if bag["status"] == "IN_BUFFER"
            },
        )
        self.assertEqual(
            sum(
                bag["status"] in ("CREATED", "IN_BUFFER", "LOADING", "LOADED")
                for bag in self.engine.state["bags"]
            ),
            len(self.engine.state["bags"]),
        )

    def test_ten_passengers_transfer_once_from_exterior_to_category_then_board(self):
        state = self.engine.start_trial(10, seed=21, gate_capacity=2)
        categories = [
            "CREW",
            "ECONOMY",
            "BUSINESS",
            "ECONOMY",
            "CREW",
            "BUSINESS",
            "ECONOMY",
            "BUSINESS",
            "CREW",
            "ECONOMY",
        ]
        for passenger, category in zip(self.engine.state["passengers"], categories):
            passenger["passenger_class"] = category

        state = self.advance_to_checkpoint()
        self.assertEqual(state["active_stage"], "ARRIVAL_CHECKIN")
        self.assertEqual(state["completed_count"], 10)
        self.assertTrue(
            all(
                passenger["current_queue"] == "Exterior Waiting Queue"
                for passenger in self.engine.state["passengers"]
            )
        )
        flow_events = self.engine.state["event_log"]
        entry_events = [
            (index, event)
            for index, event in enumerate(flow_events)
            if event["event_type"] == "ENTRANCE_ADMITTED"
        ]
        queue_events = [
            (index, event)
            for index, event in enumerate(flow_events)
            if event["event_type"] == "WAITING_QUEUE_REGISTERED"
        ]
        self.assertEqual(len(entry_events), 10)
        self.assertEqual(len(queue_events), 10)
        for (next_entry_index, _), (previous_arrival_index, previous_arrival) in zip(
            entry_events[1:], queue_events
        ):
            previous_entry_index = next(
                index
                for index, event in entry_events
                if event["entity_id"] == previous_arrival["entity_id"]
            )
            self.assertLess(previous_entry_index, previous_arrival_index)
            self.assertLess(previous_arrival_index, next_entry_index)

        self.engine.continue_stage()
        state = self.advance_to_checkpoint()
        self.assertEqual(state["active_stage"], "SECURITY")
        self.assertEqual(state["completed_count"], 10)
        for passenger in self.engine.state["passengers"]:
            self.assertEqual(passenger["status"], "SECURITY_COMPLETED")
            self.assertEqual(passenger["movement_state"], "idle")
            expected_point = airport_point(
                "securityHolding",
                passenger["security_holding_position"],
                lane=passenger["passenger_class"],
            )
            self.assertEqual((passenger["x"], passenger["y"]), expected_point)
            self.assertIn(passenger["passenger_class"].title(), passenger["current_queue"])
        self.assertEqual(
            state["resources"]["security_lanes"],
            {"CREW": 0, "BUSINESS": 0, "ECONOMY": 0},
        )

        events = self.engine.state["event_log"]
        admissions = [
            (index, event)
            for index, event in enumerate(events)
            if event["event_type"] == "SECURITY_QUEUE_ADMIT"
        ]
        arrivals = [
            (index, event)
            for index, event in enumerate(events)
            if event["event_type"] == "PASSENGER_MOVED"
        ]
        self.assertEqual(len(admissions), 10)
        for (next_index, _), (_, previous_admission) in zip(admissions[1:], admissions):
            previous_arrival_index = next(
                index
                for index, event in arrivals
                if event["entity_id"] == previous_admission["entity_id"]
                and "security queue" in event["message"]
            )
            self.assertLess(previous_arrival_index, next_index)

        self.engine.continue_stage()
        category_positions = {
            passenger["id"]: (passenger["x"], passenger["y"])
            for passenger in self.engine.state["passengers"]
        }
        state = self.engine.advance(0.1)
        self.assertEqual(state["active_stage"], "BOARDING")
        self.assertEqual(
            sum(len(semaphore.active_ids) for semaphore in self.engine.gate_semaphores.values()),
            3,
        )
        waiting_in_category = [
            passenger
            for passenger in self.engine.state["passengers"]
            if passenger["status"] == "WAITING_FOR_GATE_IN_CATEGORY"
        ]
        self.assertEqual(len(waiting_in_category), 7)
        for passenger in waiting_in_category:
            self.assertEqual(
                (passenger["x"], passenger["y"]),
                category_positions[passenger["id"]],
            )
            self.assertNotEqual(passenger["current_queue"], "Exterior Waiting Queue")

        state = self.engine.advance(0.1)
        active_gate_ids = {
            gate["id"]: gate["occupants"] for gate in state["resources"]["gates"]
        }
        self.assertEqual(sum(len(occupants) for occupants in active_gate_ids.values()), 6)
        self.assertTrue(
            all(
                len(
                    {
                        next(
                            passenger["gate_slot_position"]
                            for passenger in self.engine.state["passengers"]
                            if passenger["id"] == passenger_id
                        )
                        for passenger_id in occupants
                    }
                )
                == len(occupants)
                for occupants in active_gate_ids.values()
            )
        )

        state = self.advance_to_checkpoint()
        self.assertEqual(state["active_stage"], "BOARDING")
        self.assertEqual(state["completed_count"], 10)
        self.assertTrue(
            all(
                passenger["status"] == "COMPLETED"
                and passenger["current_queue"].startswith("Boarded at G")
                and passenger["assigned_gate"] == {
                    "CREW": "G1",
                    "BUSINESS": "G2",
                    "ECONOMY": "G3",
                }[passenger["passenger_class"]]
                for passenger in self.engine.state["passengers"]
            )
        )
        self.assertTrue(
            all(
                passenger["current_queue"] != "Exterior Waiting Queue"
                and passenger["visible"] is False
                for passenger in self.engine.state["passengers"]
            )
        )
        self.assertTrue(
            all(not semaphore.active_ids for semaphore in self.engine.gate_semaphores.values())
        )

    def test_round_robin_records_quantum_expiry(self):
        self.engine.start_trial(1, algorithm="RR", seed=9)
        passenger = self.engine.state["passengers"][0]
        passenger["service_time"] = 7.0
        passenger["burst_time"] = 7.0
        passenger["remaining_time"] = 7.0
        self.engine.advance(5)
        state = self.engine.advance(3)
        expiries = [
            event for event in state["event_log"] if event["event_type"] == "QUANTUM_EXPIRE"
        ]
        self.assertGreaterEqual(len(expiries), 1)
        self.assertEqual(state["trial_status"], "RUNNING")
        self.assertEqual(state["passengers"][0]["service_status"], "Currently Serving")
        self.assertGreater(state["passengers"][0]["remaining_time"], 0)

    def test_priority_policy_does_not_bypass_single_passenger_entrance(self):
        self.engine.start_trial(4, algorithm="Priority", seed=9)
        for passenger in self.engine.state["passengers"]:
            passenger["arrival_time"] = 0.0
        state = self.advance_to_checkpoint()
        admissions = [
            event["entity_id"]
            for event in state["event_log"]
            if event["event_type"] == "ENTRANCE_ADMITTED"
        ]
        self.assertEqual(admissions, ["P001", "P002", "P003", "P004"])
        self.assertFalse(
            any(event["event_type"] == "PREEMPT" for event in state["event_log"])
        )

    def test_all_six_stages_complete_and_resources_reconcile(self):
        state = self.engine.start_trial(3, seed=7)
        passenger_ids = [row["passenger_id"] for row in state["passengers"]]
        expected_stages = [
            "ARRIVAL_CHECKIN",
            "SECURITY",
            "BOARDING",
            "BAGGAGE",
            "FLIGHT_BOARD",
            "RUNWAY",
        ]
        for stage_index, stage_id in enumerate(expected_stages):
            state = self.advance_to_checkpoint()
            self.assertEqual(state["active_stage"], stage_id)
            self.assertEqual(state["stage_progress"], 100.0)
            self.assertEqual(len(state["passengers"]), 3)
            if stage_id == "BOARDING":
                self.assertEqual(sum(gate["capacity"] for gate in state["resources"]["gates"]), 3)
                for gate in state["resources"]["gates"]:
                    self.assertEqual(gate["available"], gate["capacity"])
                    self.assertEqual(gate["occupants"], [])
            if stage_id == "BAGGAGE":
                self.assertEqual(state["resources"]["baggage_buffer"]["occupancy"], 0)
                self.assertTrue(all(bag["status"] == "LOADED" for bag in state["bags"]))
                self.assertIn("producer_state", state["baggage_demo"])
                self.assertIn("consumer_state", state["baggage_demo"])
                self.assertTrue(all(bag["lifecycle"] == "COMPLETED" for bag in state["bags"]))
                self.assertEqual(state["baggage_summary"]["produced"], len(state["bags"]))
                self.assertEqual(state["baggage_summary"]["inserted"], len(state["bags"]))
                self.assertEqual(state["baggage_summary"]["consumed"], len(state["bags"]))
                self.assertEqual(state["baggage_summary"]["completed"], len(state["bags"]))
                self.assertEqual(state["baggage_summary"]["inside_buffer"], 0)
            if stage_id == "FLIGHT_BOARD":
                self.assertEqual(state["flight_board"]["G1"], "11:20")
                self.assertIsNone(state["resources"]["flight_board_mutex_owner"])
                self.assertEqual(state["race_demo"]["phase"], "MUTEX")
                self.assertEqual(state["race_demo"]["updated_value"], "11:20")
            if stage_index < len(expected_stages) - 1:
                state = self.engine.continue_stage()
                self.assertEqual(state["active_stage_index"], stage_index + 1)
                self.assertEqual(state["stage_progress"], 0.0)
                self.assertEqual(
                    [row["passenger_id"] for row in state["passengers"]],
                    passenger_ids,
                )
                if stage_id == "SECURITY":
                    state = self.engine.advance(0.1)
                    active_permits = sum(
                        len(gate["occupants"]) for gate in state["resources"]["gates"]
                    )
                    self.assertLessEqual(active_permits, 3)
        self.assertEqual(state["trial_status"], "FINAL_COMPLETE")
        self.assertEqual(state["stage_progress"], 100.0)
        self.assertIsNone(state["resources"]["runway_mutex_owner"])
        self.assertTrue(all(plane["status"] == "DEPARTED" for plane in state["aircraft"]))

    def test_manual_emergency_uses_same_runway_queue_and_mutex(self):
        self.engine.start_trial(1, seed=2)
        state = self.engine.spawn_aircraft("EMERGENCY")
        emergency = next(plane for plane in state["aircraft"] if plane["aircraft_type"] == "EMERGENCY")
        self.assertEqual(emergency["priority"], 0)
        self.assertEqual(emergency["status"], "WAITING_RUNWAY")
        self.assertTrue(
            any(event["event_type"] == "MANUAL_AIRCRAFT_SPAWNED" for event in state["event_log"])
        )

    def test_compare_runs_are_repeatable_and_report_all_algorithms(self):
        first = self.engine.compare_algorithms(8, seed=12)
        second = self.engine.compare_algorithms(8, seed=12)
        self.assertEqual(first, second)
        self.assertEqual(
            [result["algorithm"] for result in first["results"]],
            ["FCFS", "SJF", "SRTF", "RR", "Priority", "HRRN"],
        )
        self.assertTrue(
            all(
                math.isfinite(result["waiting_time"])
                and result["throughput"] > 0
                for result in first["results"]
            )
        )
        self.assertGreater(len({result["waiting_time"] for result in first["results"]}), 1)

    def test_step_forward_advances_to_one_backend_event_and_pauses(self):
        self.engine.start_trial(2, seed=12)
        self.engine.pause()
        state = self.engine.step_forward()
        self.assertEqual(state["trial_status"], "PAUSED")
        self.assertTrue(
            any(
                event["event_type"] in ("PASSENGER_MOVED", "DISPATCH")
                for event in state["event_log"]
            )
        )


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.previous_engine = app_module.engine
        app_module.engine = SimulationEngine()
        flask_app.config.update(TESTING=True)
        self.client = flask_app.test_client()

    def tearDown(self):
        app_module.engine = self.previous_engine

    def test_start_state_validation_and_compare_routes(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Simulation Process", response.data)

        invalid = self.client.post("/api/start", json={"capacity": 101})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("between 1 and 20", invalid.get_json()["error"])

        started = self.client.post(
            "/api/start",
            json={"capacity": 2, "algorithm": "FCFS", "seed": 11, "gate_capacity": 2},
        )
        self.assertEqual(started.status_code, 200)
        self.assertEqual(len(started.get_json()["state"]["passengers"]), 2)
        self.assertEqual(started.get_json()["state"]["gate_capacity"], 2)

        invalid_gate_capacity = self.client.post(
            "/api/start",
            json={"capacity": 2, "gate_capacity": 4},
        )
        self.assertEqual(invalid_gate_capacity.status_code, 400)

        stepped_engine = app_module.engine
        stepped_engine.pause()
        stepped = self.client.post("/api/step", json={})
        self.assertEqual(stepped.status_code, 200)
        self.assertEqual(stepped.get_json()["state"]["trial_status"], "PAUSED")

        comparison = self.client.get("/api/compare?capacity=2&seed=11")
        self.assertEqual(comparison.status_code, 200)
        self.assertEqual(len(comparison.get_json()["comparison"]["results"]), 6)


if __name__ == "__main__":
    unittest.main()
