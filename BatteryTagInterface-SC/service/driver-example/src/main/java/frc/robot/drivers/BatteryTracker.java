package frc.robot.drivers;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.util.UUID;
import org.wpilib.networktables.BooleanSubscriber;
import org.wpilib.networktables.DoublePublisher;
import org.wpilib.networktables.DoubleSubscriber;
import org.wpilib.networktables.IntegerPublisher;
import org.wpilib.networktables.IntegerSubscriber;
import org.wpilib.networktables.NetworkTableInstance;
import org.wpilib.networktables.StringPublisher;
import org.wpilib.networktables.StringSubscriber;

/** Optional robot client for the Battery Tracker service on SystemCore. */
public final class BatteryTracker implements AutoCloseable {
  public static final String DRIVER_VERSION = "1.11.2";

  public record Snapshot(boolean tagPresent, String serial, String firstUse,
      int chargeCycles, int statusCode, Integer sessionId,
      Double sessionEnergyKj, boolean pendingWrite) {}

  private final NetworkTableInstance instance = NetworkTableInstance.create();
  private final StringSubscriber serviceVersion;
  private final IntegerSubscriber serviceProtocol;
  private final StringSubscriber legacyState;
  private final BooleanSubscriber tagPresent;
  private final StringSubscriber serial;
  private final StringSubscriber firstUse;
  private final IntegerSubscriber chargeCycles;
  private final IntegerSubscriber statusCode;
  private final IntegerSubscriber sessionId;
  private final DoubleSubscriber sessionEnergyKj;
  private final BooleanSubscriber pendingWrite;
  private final StringPublisher driverVersion;
  private final StringPublisher driverRunId;
  private final IntegerPublisher driverSequence;
  private final DoublePublisher driverVoltage;
  private final DoublePublisher driverPower;
  private final DoublePublisher driverEnergy;
  private final StringPublisher jsonDriver;
  private final boolean useJsonDriver;
  private final String runId = UUID.randomUUID().toString();
  private long sequence = 0;
  private long lastPublishNs = 0;
  private Double powerWatts;
  private Double cumulativeEnergyKj;

  public BatteryTracker() {
    this(false);
  }

  /** Set true to send the older single-topic JSON driver sample. */
  public BatteryTracker(boolean useJsonDriver) {
    this.useJsonDriver = useJsonDriver;
    instance.setServer("127.0.0.1", 6810);
    instance.startClient("BatteryTrackerDriver");
    serviceVersion = instance.getStringTopic("/BatteryTracker/Service/Version").subscribe("");
    serviceProtocol = instance.getIntegerTopic("/BatteryTracker/Service/Protocol").subscribe(-1);
    legacyState = instance.getStringTopic("/BatteryTracker/State").subscribe("");
    tagPresent = instance.getBooleanTopic("/BatteryTracker/Tag/Present").subscribe(false);
    serial = instance.getStringTopic("/BatteryTracker/Tag/SerialNumber").subscribe("");
    firstUse = instance.getStringTopic("/BatteryTracker/Tag/FirstUseUtc").subscribe("");
    chargeCycles = instance.getIntegerTopic("/BatteryTracker/Tag/ChargeCycles").subscribe(-1);
    statusCode = instance.getIntegerTopic("/BatteryTracker/Tag/StatusCode").subscribe(-1);
    sessionId = instance.getIntegerTopic("/BatteryTracker/Session/Id").subscribe(-1);
    sessionEnergyKj = instance.getDoubleTopic("/BatteryTracker/Session/EnergyKj").subscribe(-1);
    pendingWrite = instance.getBooleanTopic("/BatteryTracker/Service/PendingWrite").subscribe(false);
    driverVersion = instance.getStringTopic("/BatteryTracker/Driver/Version").publish();
    driverRunId = instance.getStringTopic("/BatteryTracker/Driver/RunId").publish();
    driverSequence = instance.getIntegerTopic("/BatteryTracker/Driver/Sequence").publish();
    driverVoltage = instance.getDoubleTopic("/BatteryTracker/Driver/VoltageV").publish();
    driverPower = instance.getDoubleTopic("/BatteryTracker/Driver/PowerW").publish();
    driverEnergy = instance.getDoubleTopic("/BatteryTracker/Driver/EnergyKj").publish();
    jsonDriver = instance.getStringTopic("/BatteryTracker/Driver").publish();
  }

  /** Call from robotPeriodic. Voltage comes from RobotController in the example. */
  public void periodic(double voltageV) {
    long now = System.nanoTime();
    if (now - lastPublishNs < 100_000_000L) return;
    lastPublishNs = now;
    requireServiceVersion();
    double measuredVoltage = Double.isFinite(voltageV) && voltageV > 0 ? voltageV : -1;
    if (useJsonDriver) {
      JsonObject sample = new JsonObject();
      sample.addProperty("protocol", 1);
      sample.addProperty("driverVersion", DRIVER_VERSION);
      sample.addProperty("runId", runId);
      sample.addProperty("seq", ++sequence);
      if (measuredVoltage >= 0) sample.addProperty("voltageV", measuredVoltage);
      if (powerWatts != null) sample.addProperty("powerW", powerWatts);
      if (cumulativeEnergyKj != null) sample.addProperty("energyKj", cumulativeEnergyKj);
      jsonDriver.set(sample.toString());
    } else {
      // Sequence is the commit marker. Publish it after every measurement.
      driverVersion.set(DRIVER_VERSION);
      driverRunId.set(runId);
      driverVoltage.set(measuredVoltage);
      driverPower.set(powerWatts == null ? -1 : powerWatts);
      driverEnergy.set(cumulativeEnergyKj == null ? -1 : cumulativeEnergyKj);
      driverSequence.set(++sequence);
    }
  }

  /** Optional robot-computed power. Pass null if unavailable. */
  public void setPowerWatts(Double value) {
    powerWatts = validMeasurement(value);
  }

  /** Optional cumulative energy since this robot program started. Pass null if unavailable. */
  public void setCumulativeEnergyKj(Double value) {
    cumulativeEnergyKj = validMeasurement(value);
  }

  private static Double validMeasurement(Double value) {
    if (value != null && (!Double.isFinite(value) || value < 0)) {
      throw new IllegalArgumentException("Measurement must be finite and nonnegative");
    }
    return value;
  }

  public boolean isConnected() {
    requireServiceVersion();
    return instance.isConnected() && (!serviceVersion.get().isEmpty() || !legacyState.get().isEmpty());
  }

  public Snapshot snapshot() {
    requireServiceVersion();
    long id = sessionId.get();
    double energy = sessionEnergyKj.get();
    return new Snapshot(tagPresent.get(), serial.get(), firstUse.get(),
        (int) chargeCycles.get(), (int) statusCode.get(),
        id < 0 ? null : (int) id, energy < 0 ? null : energy, pendingWrite.get());
  }

  private void requireServiceVersion() {
    String reported = serviceVersion.get();
    if (!reported.isEmpty()) {
      if (serviceProtocol.get() != 1 || !DRIVER_VERSION.equals(reported)) {
        throw new IllegalStateException("Battery Tracker robot driver " + DRIVER_VERSION
            + " does not match service " + reported + ". Deploy the matching WPILib example.");
      }
      return;
    }
    String raw = legacyState.get();
    if (raw.isEmpty()) return;
    JsonObject root;
    try {
      root = JsonParser.parseString(raw).getAsJsonObject();
    } catch (RuntimeException error) {
      throw new IllegalStateException("Battery Tracker service state is invalid", error);
    }
    reported = root.has("version") ? root.get("version").getAsString() : "";
    if (!DRIVER_VERSION.equals(reported)) {
      throw new IllegalStateException("Battery Tracker robot driver " + DRIVER_VERSION
          + " does not match service " + reported + ". Deploy the matching WPILib example.");
    }
  }

  @Override
  public void close() {
    jsonDriver.close();
    driverEnergy.close();
    driverPower.close();
    driverVoltage.close();
    driverSequence.close();
    driverRunId.close();
    driverVersion.close();
    pendingWrite.close();
    sessionEnergyKj.close();
    sessionId.close();
    statusCode.close();
    chargeCycles.close();
    firstUse.close();
    serial.close();
    tagPresent.close();
    legacyState.close();
    serviceProtocol.close();
    serviceVersion.close();
    instance.stopClient();
    instance.close();
  }
}
