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

    // If your robot computes total battery power or cumulative energy, call
    // battery.setPowerWatts(value) or battery.setCumulativeEnergyKj(value).
    BatteryTracker.Snapshot tag = battery.snapshot();
    telemetry.getEntry("ServiceConnected").setBoolean(battery.isConnected());
    telemetry.getEntry("TagPresent").setBoolean(tag.tagPresent());
    telemetry.getEntry("SerialNumber").setString(tag.serial());
    telemetry.getEntry("FirstUse").setString(tag.firstUse());
    telemetry.getEntry("ChargeCycles").setDouble(tag.chargeCycles());
    telemetry.getEntry("StatusCode").setDouble(tag.statusCode());
    telemetry.getEntry("SessionId").setDouble(tag.sessionId() == null ? -1 : tag.sessionId());
    telemetry.getEntry("SessionEnergyKj").setDouble(tag.sessionEnergyKj() == null ? 0 : tag.sessionEnergyKj());
    telemetry.getEntry("PendingWrite").setBoolean(tag.pendingWrite());
  }

  @Override
  public void close() {
    battery.close();
    super.close();
  }
}
