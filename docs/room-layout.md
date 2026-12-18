# Room layout: one station for A1, B1 and C5

The brief requires all events to work with **one** station layout
(requirement 6). Ours works because all three events use a station that is
fixed to a table:

* **B1** needs the accelerometer on the table top.
* **A1** needs the ultrasonic beam along the path a person walks towards the
  table, with the PIR slightly to one side.
* **C5** needs the light sensor facing the room's lamp, and the same
  ultrasonic beam ending on an empty-room reference surface.

## 1. Top view

```
                  Back wall / cupboard  (flat, hard: ultrasonic reference)
   ┌───────────────────────────────────────────────────────────────┐
   │                                ▲                              │
   │                                │  reference distance          │
   │      window                    │  ≈ 3.2 m (measure it!)       │
   │      (blinds closed)           │                              │
   │                    ·  PIR cone │ (110-120°)  ·                │
   │                 ·              │                 ·            │
   │              ·        A1 approach path           ·            │
   │          ── walk outside the beam ──►   (A1 true negative:    │
   │             ·                  │           PIR yes, distance no)
   │                 ·              │  ultrasonic beam (~15°)      │
   │                    ·           │                              │
   │                         ┌──────┴──────┐                       │
   │     clap here (B1 TN) X │   STATION   │   ◄── table          │
   │     2 m from table      │ PIR US MIC  │                       │
   │                         │ ACC  LUX  ◘ │   ◘ = OLED faces user │
   │                         └─────────────┘                       │
   │                            chair (in the beam, ≈0.9 m)        │
   │                                         (L) ceiling lamp       │
   └──────────────────────────── door ─────────────────────────────┘
```

(Seen from above. The beam points away from the station, across the room.)

## 2. Where each part goes and why

| Part | Placement | Reason |
| --- | --- | --- |
| Station (breadboard + Pi) | Taped flat on the table near one wall, ultrasonic facing into the room | One fixed point. The table is the B1 surface. |
| **HC-SR04** | Front edge of the station, horizontal, about 0.75 m high (table height), pointing at a flat, hard wall or cupboard 2-4 m away | A1 sees the walker's torso, not chair legs. C5 needs a stable empty-room reference (`events.C5.empty_reference_m`). Narrow 15° cone, so the zone is almost a line: keep it clear of furniture. |
| **HC-SR501 PIR** | On the station, about 10-20 cm to the side of the ultrasonic, turned slightly towards the path | The PIR detects sideways movement best (brief section 3). Offset from the beam, a person walking straight at the station still crosses its zones sideways. Trimmers: hold time minimum, range about 4 m. |
| **MPU-6050 (GY-521)** | On the breadboard, which is pressed flat on the table with thin, rigid double-sided tape; cables secured | The accelerometer only feels the surface it is fixed to. Foam tape would damp the knock. |
| **INMP441** | On the station, hole facing up, not covered | Omnidirectional; a knock near the station is far louder than the background. |
| **VEML7700** | Facing up towards the ceiling lamp, not shaded by the Pi or cables, turned away from the window | It measures the light that reaches it. C5 must see the lamp, not the daylight (see docs/c5-light-left-on.md). |
| **OLED** | Station front, readable from the chair and visible in the video frame | Brief 8.3: the event and the notification must be filmed together. |
| Chair | In the ultrasonic beam at about 0.9 m | Whoever works at the station is seen by the ultrasonic even when sitting still. This is what stops C5 while the PIR is silent (`c5_neg_person_still`). |

## 3. Stimuli for the demo and videos

| Event | True positive (repeat ≥ 2×) | True negative (one sensor only) |
| --- | --- | --- |
| A1 | Walk from the back wall straight to the station | Walk across the room outside the beam (PIR only); push a rolling chair along the beam (distance only) |
| B1 | Knock once on the table near the station | Clap 2 m away from the table (sound only); lean on the table (vibration only); knock twice quickly (sequence, not single) |
| C5 | Lamp on, leave the beam, stay out of view for `window_s` | Sit still on the chair (PIR silent, ultrasonic sees you); switch the lamp off on the way out |

## 4. What to measure in the room (and write into config.yaml)

1. `events.C5.empty_reference_m` and `empty_tolerance_m`: 2 minutes with the
   room empty (median and spread).
2. `events.C5.lux_on` / `lux_off`: lamp on/off, at the time of day of the demo.
3. A1: 10 walks; note the slope, the drop and the PIR-to-distance delay.
4. B1: 20 knocks, claps and leans; note the feature values.
5. Draw this diagram again with the real distances for the room-layout slide
   (slide 3 of the presentation). Redo the measurements in the seminar room
   during the test session on 20 January.

## 5. Limitations of this layout (for the limitations slide)

* A person sitting still **outside** the beam is invisible to both the PIR and
  the ultrasonic, so C5 could fire wrongly.
* The ultrasonic zone is a line: A1 only recognises approaches along that path.
* Strong daylight on the light sensor can look like the lamp being on.
