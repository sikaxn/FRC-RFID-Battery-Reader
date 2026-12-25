package frc.robot;

import frc.robot.drivers.BatteryTracker;
import org.wpilib.framework.TimedRobot;
import org.wpilib.networktables.NetworkTable;
import org.wpilib.networktables.NetworkTableInstance;
import org.wpilib.system.RobotController;

/** Minimal Battery Tracker example. The SystemCore service owns the tag and usage session. */
public class Robot extends TimedRobot {
  private final BatteryTracker battery = new BatteryTracker();
  private final NetworkTable telemetry = NetworkTableInstance.getDefault().getTable("BatteryTracker");

  @Override
  public void robotPeriodic() {
    // The service tracks enable sessions on its own. Robot voltage supplies
    // a minimum-voltage measurement for each session.
    battery.periodic(RobotController.getBatteryVoltage());

    // A subsystem with measured energy can call recordEnergyUsedJoules(deltaJ).
    // The driver accumulates those manual increments for the service.
    BatteryTracker.Snapshot tag = battery.snapshot();
    telemetry.getEntry("ServiceConnected").setBoolean(battery.isConnected());
    telemetry.getEntry("TagPresent").setBoolean(tag.tagPresent());
    telemetry.getEntry("LastKnownBattery").setBoolean(tag.lastKnown());
    telemetry.getEntry("ReaderUID").setString(tag.readerUid());
    telemetry.getEntry("SerialNumber").setString(tag.serial());
    telemetry.getEntry("FirstUse").setString(tag.firstUse());
    telemetry.getEntry("ChargeCycles").setDouble(tag.chargeCycles());
    telemetry.getEntry("StatusCode").setDouble(tag.statusCode());
    telemetry.getEntry("SessionId").setDouble(tag.sessionId() == null ? -1 : tag.sessionId());
    telemetry.getEntry("SessionEnergyKj").setDouble(tag.sessionEnergyKj() == null ? 0 : tag.sessionEnergyKj());
    telemetry.getEntry("PendingWrite").setBoolean(tag.pendingWrite());
  }

  /** Call when another part of robot code has measured an energy increment.
   * For example, integrate volts × amps × seconds and pass the resulting joules.
   * Tag data can be last-known while TagPresent is false; this method only
   * reports measurements and does not write a tag.
   */
  public void recordEnergyUsedJoules(double joules) {
    battery.addManualEnergyKj(joules / 1000.0);
  }

  @Override
  public void close() {
    battery.close();
    super.close();
  }
}
