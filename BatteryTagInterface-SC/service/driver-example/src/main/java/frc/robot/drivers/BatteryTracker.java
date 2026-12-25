package frc.robot.drivers;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.util.UUID;
import org.wpilib.networktables.NetworkTableInstance;
import org.wpilib.networktables.StringPublisher;
import org.wpilib.networktables.StringSubscriber;

/** Optional robot client for the Battery Tracker service on SystemCore. */
public final class BatteryTracker implements AutoCloseable {
  public record Snapshot(boolean tagPresent, String serial, String firstUse,
      int chargeCycles, int statusCode, Integer sessionId,
      Double sessionEnergyKj, boolean pendingWrite) {}

  private final NetworkTableInstance instance = NetworkTableInstance.create();
  private final StringSubscriber state;
  private final StringPublisher driver;
  private final String runId = UUID.randomUUID().toString();
  private long sequence = 0;
  private long lastPublishNs = 0;
  private Double powerWatts;
  private Double cumulativeEnergyKj;

  public BatteryTracker() {
    instance.setServer("127.0.0.1", 6810);
    instance.startClient("BatteryTrackerDriver");
    state = instance.getStringTopic("/BatteryTracker/State").subscribe("");
    driver = instance.getStringTopic("/BatteryTracker/Driver").publish();
  }

  /** Call from robotPeriodic. Voltage comes from RobotController in the example. */
  public void periodic(double voltageV) {
    long now = System.nanoTime();
    if (now - lastPublishNs < 100_000_000L) return;
    lastPublishNs = now;
    JsonObject sample = new JsonObject();
    sample.addProperty("protocol", 1);
    sample.addProperty("runId", runId);
    sample.addProperty("seq", ++sequence);
    if (Double.isFinite(voltageV) && voltageV > 0) sample.addProperty("voltageV", voltageV);
    if (powerWatts != null) sample.addProperty("powerW", powerWatts);
    if (cumulativeEnergyKj != null) sample.addProperty("energyKj", cumulativeEnergyKj);
    driver.set(sample.toString());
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
    return instance.isConnected() && !state.get().isEmpty();
  }

  public Snapshot snapshot() {
    try {
      JsonObject root = JsonParser.parseString(state.get()).getAsJsonObject();
      JsonObject battery = object(root, "battery");
      JsonObject service = object(root, "service");
      return new Snapshot(bool(root, "tagPresent"), string(battery, "sn"),
          string(battery, "fu"), integer(battery, "cc", 0), integer(battery, "n", -1),
          nullableInteger(service, "sessionId"), nullableDouble(service, "sessionEnergyKj"),
          bool(service, "pendingWrite"));
    } catch (RuntimeException ignored) {
      return new Snapshot(false, "", "", 0, -1, null, null, false);
    }
  }

  private static JsonObject object(JsonObject source, String key) {
    return source != null && source.has(key) && source.get(key).isJsonObject()
        ? source.getAsJsonObject(key) : null;
  }

  private static String string(JsonObject source, String key) {
    return source != null && source.has(key) && !source.get(key).isJsonNull()
        ? source.get(key).getAsString() : "";
  }

  private static boolean bool(JsonObject source, String key) {
    return source != null && source.has(key) && !source.get(key).isJsonNull()
        && source.get(key).getAsBoolean();
  }

  private static int integer(JsonObject source, String key, int fallback) {
    Integer value = nullableInteger(source, key);
    return value == null ? fallback : value;
  }

  private static Integer nullableInteger(JsonObject source, String key) {
    return source != null && source.has(key) && !source.get(key).isJsonNull()
        ? source.get(key).getAsInt() : null;
  }

  private static Double nullableDouble(JsonObject source, String key) {
    return source != null && source.has(key) && !source.get(key).isJsonNull()
        ? source.get(key).getAsDouble() : null;
  }

  @Override
  public void close() {
    driver.close();
    state.close();
    instance.stopClient();
    instance.close();
  }
}
