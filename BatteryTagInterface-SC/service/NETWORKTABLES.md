# Battery Tracker NetworkTables guide

Battery Tracker's service uses RobotPy NTCore internally. Robot teams can use
ordinary WPILib NetworkTables clients; no RobotPy code is needed in the robot
project. The service owns the reader, battery sessions, and tag writes.

## Connect

Connect an NT4 client to `127.0.0.1:6810` on SystemCore, or to the SystemCore
address on port `6810` from another device. Topics below are under
`/BatteryTracker/`. The service publishes its values about once per second.

## Read battery state

| Topic | NT type | Value |
| --- | --- | --- |
| `Service/Version` | String | Installed service version, currently `1.11.2` |
| `Service/Protocol` | Integer | `1` |
| `Service/PendingWrite` | Boolean | An automatic or queued tag write remains |
| `Service/QueuedWrite` | Boolean | A write is in the queue |
| `Service/WriteInProgress` | Boolean | NFC write is underway |
| `Service/DriverVersionMismatch` | Boolean | Version check rejected a driver sample |
| `Service/TagSwapped` | Boolean | A different UID appeared during this boot |
| `Service/RecoveryConflict` | String | Why a prior boot's pending usage was skipped, or empty |
| `Tag/Present` | Boolean | A valid initialized battery tag is present |
| `Tag/UID` | String | Current valid tag UID, or empty |
| `Tag/SerialNumber` | String | Battery serial, or empty |
| `Tag/FirstUseUtc` | String | On-tag `YYMMDDHHMM`, or empty |
| `Tag/ChargeCycles` | Integer | Charge cycles, or `-1` when absent |
| `Tag/StatusCode` | Integer | `0` Normal, `1` Practice, `2` Scrap, `3` Other; `-1` when absent |
| `Tag/UsageCount` | Integer | Number of usage entries, or `-1` when absent |
| `Session/Id` | Integer | Current robot usage ID, or `-1` |
| `Session/EnergyKj` | Double | Session energy in kJ, or `-1` |
| `Session/MinimumVoltageV` | Double | Session minimum voltage, or `-1` |
| `Session/InstantPowerW` | Double | Latest robot power, or `-1` |
| `Session/LiveVoltageV` | Double | Latest robot voltage, or `-1` |

`-1` means unavailable for numeric status values; it is never a measurement.
Subscribe only to topics you need. For example, with WPILib Java:

```java
NetworkTableInstance nt = NetworkTableInstance.create();
nt.setServer("127.0.0.1", 6810);
nt.startClient("MyBatteryClient");
StringSubscriber version = nt.getStringTopic("/BatteryTracker/Service/Version").subscribe("");
StringSubscriber serial = nt.getStringTopic("/BatteryTracker/Tag/SerialNumber").subscribe("");
BooleanSubscriber pending = nt.getBooleanTopic("/BatteryTracker/Service/PendingWrite").subscribe(false);
// Read version.get(), serial.get(), and pending.get() in robotPeriodic().
```

Close the subscribers and NT instance when your robot program stops. The
downloadable WPILib project on Help contains a complete Java example.

## Send optional robot measurements

Publish these topics under `/BatteryTracker/Driver/` every 100 ms while the robot
program is running. Publish `Sequence` **last**; it marks a complete sample.

| Topic | NT type | Value |
| --- | --- | --- |
| `Version` | String | `1.11.2` when version enforcement is enabled |
| `RunId` | String | New stable ID, 1–64 characters, for each robot program run |
| `Sequence` | Integer | Increasing nonnegative number; publish last |
| `VoltageV` | Double | Battery voltage in V, or `-1` if unavailable |
| `PowerW` | Double | Instantaneous power in W, or `-1` if unavailable |
| `EnergyKj` | Double | Cumulative energy in kJ since this RunId began, or `-1` |

Publish all three measurement fields each sample, using `-1` for unavailable
ones. The service accepts finite, nonnegative measurements. If both power and
cumulative energy are available, it uses changes in cumulative energy. The
robot enable state comes from SystemCore; no robot enable or tag-write command
exists on NT.

The bundled Java class uses these typed topics by default. Its
`BatteryTracker.periodic(voltageV)` sends voltage; call `setPowerWatts(value)` or
`setCumulativeEnergyKj(value)` when your robot can supply more measurements.

## Version checking for your own client

The bundled Java driver compares `Service/Version` with its `DRIVER_VERSION` and
throws an error if they differ. By default the service also rejects a missing
or mismatched `Driver/Version`, and Status displays the mismatch. This catches
an old bundled Java example after a service update.

For a custom NetworkTables client, you do not need to match the bundled Java
driver version. Turn off **Settings → Robot connection → Require matching driver
version** to stop the service mismatch error and accept samples without a
`Driver/Version`. You should still check the topics and types your own client
uses. This setting does not change the bundled Java class's own check. An
absent driver is always optional and produces no version error.

## JSON driver option

If a single atomic driver sample is easier, publish a String containing JSON
to `/BatteryTracker/Driver` instead of the typed driver topics:

```json
{"protocol":1,"driverVersion":"1.11.2","runId":"robot-run-123","seq":42,"voltageV":13.8,"powerW":420.0}
```

Fields `voltageV`, `powerW`, and `energyKj` are optional. `protocol`, `runId`,
and `seq` are required. `driverVersion` is required while version enforcement
is on. The Java class can use this format with `new BatteryTracker(true)`.

The service also continues publishing `/BatteryTracker/State` as a JSON String
snapshot for advanced or existing clients. The named topics above are the
recommended way to read battery state.
