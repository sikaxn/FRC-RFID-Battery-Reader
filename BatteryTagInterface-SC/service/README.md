# Battery Tracker robot example

`driver-example/` is a small WPILib SystemCore project based on the user's
`IM-ESP32-Demo-2027-alpha7` project layout. The original repository is unchanged.
This copy contains a `BatteryTracker.java` client and a runnable `Robot.java`.
It is source only and is not installed by the IPK.

The robot client opens a separate NetworkTables connection to SystemCore's
internal server at `127.0.0.1:6810`. It subscribes to `/BatteryTracker/State`
and publishes `/BatteryTracker/Driver`. The service owns the NFC reader, battery
session, and writes. The robot program can read the tag serial, first-use date,
cycle count, status, and current session state. It also publishes those values
to its normal `BatteryTracker` NetworkTables table for dashboards.

`Robot.java` sends `RobotController.getBatteryVoltage()` every 100 ms. If robot
code measures total battery power or cumulative energy, call
`battery.setPowerWatts(value)` or `battery.setCumulativeEnergyKj(value)` before
the next `periodic()` call. Without either energy input, the service records
the usage session with unknown energy as zero in the compact tag format.

Build with WPILib's Java 25 JDK on Windows:

```powershell
cd .\BatteryTagInterface-SC\service\driver-example
.\gradlew.bat compileJava --offline '-Dorg.gradle.java.home=C:\Users\Public\wpilib\2027_alpha7\jdk'
```

The service's automatic tracking mode must be enabled in Settings. It detects
the robot enable state itself; the Java client does not control tag writes.
