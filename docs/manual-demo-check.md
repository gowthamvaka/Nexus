# Live dashboard verification

The committed application was rebuilt and started in a disposable Docker Compose stack with a fresh database. The in-app browser was used to exercise the following workflows.

| Workflow | Observed result |
| --- | --- |
| Sign in and create a default simulation | Live overview showed 110 of 110 units, six agreements and a stable plan. |
| Negotiations | Offers, counteroffers, acceptance and system commitment appeared in the message table. |
| Network | Selecting Supplier 1 filtered its shipment lots. |
| Supply disruption | Reducing S1 chips to 60 produced a new plan with 80 units and a recovery chain. |
| Analytics | Negotiated, relaxed and minimum-order benchmark results appeared. Version 1 remained available as a historical plan. |
| Simulation controls | Pause, resume and step worked. The run reached day six and displayed Completed. |

The separate automated verification passed 107 Python tests and 18 browser tests across Chromium, Firefox and WebKit. The frontend build and lint checks also passed. These checks cover the tested scenarios and do not certify a shared production deployment.

The disposable stack and its database were removed after verification.
