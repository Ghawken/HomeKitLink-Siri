"""HomeKitLink Adaptive Lighting.

One Indigo device ("HomeKitLink Adaptive Lighting") lists lights. Its published lights offer Adaptive Lighting in the
Home app; when it's turned on there, a home hub sends the light a schedule (a curve of colour temperature over the
day, adjusted for brightness) and the light must follow it itself. HomeKitLink decodes the schedule, answers Home,
and (step 2) applies it to every light in the device.

Lights in HomeKit follow their own Adaptive Lighting switch in Home; Indigo-only lights follow Home's schedule while
a published light in the device has it on. A light changed elsewhere pauses until it's turned off.

The schedule format (TransitionControl TLV) isn't published by Apple. It follows HAP-NodeJS's
AdaptiveLightingController (https://github.com/homebridge/HAP-NodeJS, Apache License 2.0), ported to Python.
"""

import base64
import datetime
import json
import logging
import os
import struct
import threading
import time

try:
    import indigo
except ImportError:   ## outside Indigo (tests)
    indigo = None

logger = logging.getLogger("Plugin.HomeKitSpawn.Adaptive")
DEBUG = False


def set_debug(enabled):
    """Plugin Config: 13. Debug Adaptive Lighting."""
    global DEBUG
    DEBUG = bool(enabled)


def _dbg(msg, *args):
    """Adaptive Lighting detail: INFO (Indigo log) when debug 13 is on, otherwise DEBUG (file only)."""
    if DEBUG:
        logger.info("Adaptive debug: " + msg, *args)
    else:
        logger.debug(msg, *args)

## The characteristics a light needs for Adaptive Lighting (with Brightness and ColorTemperature)
CHARS = ["ActiveTransitionCount", "TransitionControl", "SupportedTransitionConfiguration"]

DEVICE_TYPE = "hkAdaptive"
## A light's own offset (K) from Home's schedule, kept on the light device (HomeKitLink's props). Not "HomeKit_":
## those are removed when a device is unpublished or its HomeKit type changes.
OFFSET_KEY = "HKLS_adaptiveOffset"
APPLE_EPOCH_MS = 978307200000   ## 2001-01-01 00:00 UTC, in Unix ms

## TransitionControl TLV types (names as in HAP-NodeJS)
TC_READ = 0x01                  ## read the current transition
TC_UPDATE = 0x02                ## update (start, renew or end) a transition
UPDATE_CONFIG = 0x01            ## value transition configuration
CFG_IID = 0x01
CFG_PARAMETERS = 0x02
CFG_UNKNOWN_3 = 0x03            ## 1 when a curve is sent; missing = end Adaptive Lighting
CFG_CURVE = 0x05
CFG_UPDATE_INTERVAL = 0x06
CFG_NOTIFY_THRESHOLD = 0x08
PARAM_ID = 0x01                 ## 16 bytes
PARAM_START = 0x02              ## 8 bytes, ms since 2001-01-01
PARAM_UNKNOWN_3 = 0x03
CURVE_ENTRY = 0x01
CURVE_ADJUST_IID = 0x02
CURVE_ADJUST_RANGE = 0x03
ENTRY_FACTOR = 0x01             ## float32: mired per brightness %
ENTRY_VALUE = 0x02              ## float32: mired
ENTRY_OFFSET = 0x03             ## ms from the previous entry (interpolated)
ENTRY_DURATION = 0x04           ## ms the previous value is held
RANGE_MIN = 0x01
RANGE_MAX = 0x02
STATUS = 0x01
STATUS_IID = 0x01
STATUS_PARAMETERS = 0x02
STATUS_TIME_SINCE_START = 0x03


########################################
## TLV8 (HAP): items over 255 bytes are split into fragments of the same type; a list repeats a type,
## with an empty type-0 separator between items.

def tlv_decode(data):
    """{type: bytes, or a list of bytes when the type occurs more than once}."""
    out = {}
    i, last_type, last_len, separated = 0, None, 0, False
    while i + 2 <= len(data):
        t, n = data[i], data[i + 1]
        value = bytes(data[i + 2:i + 2 + n])
        i += 2 + n
        if t == 0 and n == 0:
            separated, last_type = True, None
            continue
        if t == last_type and last_len == 255 and not separated:   ## a fragment continues
            if isinstance(out[t], list):
                out[t][-1] += value
            else:
                out[t] += value
        elif t in out:
            if not isinstance(out[t], list):
                out[t] = [out[t]]
            out[t].append(value)
        else:
            out[t] = value
        last_type, last_len, separated = t, n, False
    return out


def _tlv_one(t, value):
    if not value:
        return bytes([t, 0])
    out = bytearray()
    for j in range(0, len(value), 255):
        chunk = value[j:j + 255]
        out += bytes([t, len(chunk)]) + chunk
    return bytes(out)


def tlv_encode(*items):
    """items: (type, bytes | int (one byte) | list of bytes)."""
    out = bytearray()
    for t, value in items:
        if isinstance(value, int):
            value = bytes([value])
        if isinstance(value, list):
            for n, item in enumerate(value):
                if n:
                    out += b"\x00\x00"
                out += _tlv_one(t, item)
        else:
            out += _tlv_one(t, value)
    return bytes(out)


def read_uint(data):
    return int.from_bytes(data or b"", "little")


def write_uint(value):
    """As HAP-NodeJS writeVariableUIntLE: 1, 2, 4 or 8 bytes."""
    value = int(value)
    for size in (1, 2, 4, 8):
        if value < 1 << (8 * size):
            return value.to_bytes(size, "little")
    raise ValueError("too large")


def read_float(data):
    return struct.unpack("<f", data[:4])[0]


def write_float(value):
    return struct.pack("<f", value)


########################################
## The schedule

def decode_update(config):
    """A transition from Home's update, or None when Home ends Adaptive Lighting."""
    if not config.get(CFG_UNKNOWN_3):
        return None
    params = tlv_decode(config[CFG_PARAMETERS])
    curve_cfg = tlv_decode(config[CFG_CURVE])
    entries = curve_cfg.get(CURVE_ENTRY) or []
    if not isinstance(entries, list):
        entries = [entries]
    if len(entries) < 2:
        raise ValueError("a curve needs two points")
    curve, previous = [], None
    for raw in entries:
        e = tlv_decode(raw)
        duration = read_uint(e[ENTRY_DURATION]) if ENTRY_DURATION in e else None
        if previous is not None:
            previous["dur"] = duration   ## an entry's duration holds the previous value (as HAP-NodeJS)
        previous = {"mired": read_float(e[ENTRY_VALUE]), "factor": read_float(e[ENTRY_FACTOR]),
                    "offset": read_uint(e[ENTRY_OFFSET])}
        curve.append(previous)
    adjust_range = tlv_decode(curve_cfg[CURVE_ADJUST_RANGE])
    start = params[PARAM_START]
    start_ms = read_uint(start) + APPLE_EPOCH_MS
    now_ms = time.time() * 1000
    return {
        "iid": read_uint(config[CFG_IID]),
        "id": params[PARAM_ID].hex(),
        "start": start.hex(),
        "id3": params[PARAM_UNKNOWN_3].hex() if PARAM_UNKNOWN_3 in params else None,
        "start_ms": start_ms,
        "offset_ms": now_ms - start_ms,   ## Home's clock vs ours: time is counted from when it arrived
        "curve": curve,
        "adjust_iid": read_uint(curve_cfg.get(CURVE_ADJUST_IID)),
        "min_brightness": struct.unpack("<I", adjust_range[RANGE_MIN][:4])[0],
        "max_brightness": struct.unpack("<I", adjust_range[RANGE_MAX][:4])[0],
        "update_ms": read_uint(config[CFG_UPDATE_INTERVAL]) if CFG_UPDATE_INTERVAL in config else 60000,
        "notify_ms": read_uint(config.get(CFG_NOTIFY_THRESHOLD)),
        "received": time.time(),
    }


def _parameters(tr):
    items = [(PARAM_ID, bytes.fromhex(tr["id"])), (PARAM_START, bytes.fromhex(tr["start"]))]
    if tr.get("id3"):
        items.append((PARAM_UNKNOWN_3, bytes.fromhex(tr["id3"])))
    return tlv_encode(*items)


def status_response(tr, since_start_ms=None):
    """The transition's status, as Home reads it (empty when none)."""
    if not tr:
        return b""
    if since_start_ms is None:
        since_start_ms = time.time() * 1000 - tr["offset_ms"] - tr["start_ms"]
    status = tlv_encode((STATUS_IID, write_uint(tr["iid"])), (STATUS_PARAMETERS, _parameters(tr)),
                        (STATUS_TIME_SINCE_START, write_uint(max(0, since_start_ms))))
    return tlv_encode((STATUS, status))


def read_response(tr):
    """The whole transition, for Home's read request."""
    entries = []
    for n, entry in enumerate(tr["curve"]):
        duration = tr["curve"][n - 1].get("dur") or 0 if n else 0
        entries.append(tlv_encode((ENTRY_FACTOR, write_float(entry["factor"])), (ENTRY_VALUE, write_float(entry["mired"])),
                                  (ENTRY_OFFSET, write_uint(entry["offset"])), (ENTRY_DURATION, write_uint(duration))))
    curve = tlv_encode((CURVE_ENTRY, entries), (CURVE_ADJUST_IID, write_uint(tr["adjust_iid"])),
                       (CURVE_ADJUST_RANGE, tlv_encode((RANGE_MIN, struct.pack("<I", tr["min_brightness"])),
                                                       (RANGE_MAX, struct.pack("<I", tr["max_brightness"])))))
    config = tlv_encode((CFG_IID, write_uint(tr["iid"])), (CFG_PARAMETERS, _parameters(tr)), (CFG_UNKNOWN_3, 1),
                        (CFG_CURVE, curve), (CFG_UPDATE_INTERVAL, write_uint(tr["update_ms"])),
                        (CFG_NOTIFY_THRESHOLD, write_uint(tr["notify_ms"])))
    return tlv_encode((TC_READ, config))


def curve_mired(tr, brightness, now=None):
    """The schedule's colour temperature (mired) now, for a brightness (%), or None past its end."""
    curve = tr["curve"]
    elapsed = (now if now is not None else time.time()) * 1000 - tr["offset_ms"] - tr["start_ms"]
    total = sum(e["offset"] + (e.get("dur") or 0) for e in curve)
    if elapsed > total:   ## Home hasn't renewed it: repeat it by time of day (whole days back)
        day = 86400000
        elapsed -= day * -(-(elapsed - total) // day)
    offset = max(elapsed, curve[0]["offset"])
    lower_offset = 0
    for n in range(len(curve) - 1):
        lower, upper = curve[n], curve[n + 1]
        hold = lower.get("dur") or 0
        lower_offset += lower["offset"]
        if lower_offset <= offset <= lower_offset + hold + upper["offset"]:
            into = offset - lower_offset
            if hold and into <= hold:
                mired, factor = lower["mired"], lower["factor"]
            else:
                share = (into - hold) / upper["offset"] if upper["offset"] > 0 else 1
                mired = lower["mired"] + (upper["mired"] - lower["mired"]) * share
                factor = lower["factor"] + (upper["factor"] - lower["factor"]) * share
            multiplier = max(tr["min_brightness"], min(tr["max_brightness"], brightness or 0))
            return mired + factor * multiplier
        lower_offset += hold
    return None


def curve_end(tr):
    """When the schedule ends (Unix seconds)."""
    total = sum(e["offset"] + (e.get("dur") or 0) for e in tr["curve"])
    return (tr["start_ms"] + tr["offset_ms"] + total) / 1000


def curve_table(tr):
    """Every point of a schedule, for the debug log: time from its start, K at 10% and 100% brightness, hold."""
    lines, at = [], 0
    for e in tr["curve"]:
        at += e["offset"]
        clock = datetime.datetime.fromtimestamp((tr["start_ms"] + tr["offset_ms"] + at) / 1000).strftime("%H:%M")
        lines.append("  +{:>5.2f} h ({}): {} K at 100%, {} K at 10%{}".format(
            at / 3600000, clock, kelvin(e["mired"] + e["factor"] * tr["max_brightness"]),
            kelvin(e["mired"] + e["factor"] * tr["min_brightness"]),
            ", held {:.0f} min".format(e["dur"] / 60000) if e.get("dur") else ""))
        at += e.get("dur") or 0
    return "\n".join(lines)


def curve_range(tr, brightness):
    """(warmest K, coolest K) of the whole schedule at a brightness (%): the ends the Warm/Cool end adjustments apply at."""
    multiplier = max(tr["min_brightness"], min(tr["max_brightness"], brightness or 0))
    mireds = [e["mired"] + e["factor"] * multiplier for e in tr["curve"]]
    return kelvin(max(mireds)), kelvin(min(mireds))


def end_adjustment(home_k, warm_k, cool_k, warm_end, cool_end):
    """K added for where Home's colour sits in its day: all of Warm end at the warmest point, all of Cool end at the
    coolest, blended in between."""
    if not (warm_end or cool_end):
        return 0
    share = (home_k - warm_k) / (cool_k - warm_k) if cool_k > warm_k else 0.5
    share = max(0.0, min(1.0, share))
    return int(round(warm_end * (1 - share) + cool_end * share))


def kelvin(mired):
    return int(round(1000000 / mired)) if mired else 0


def summary(tr):
    """One line for the log."""
    mireds = [e["mired"] for e in tr["curve"]]
    return ("{} points, {}-{} K, brightness adjustment {}-{}%, update every {} s, ends {}".format(
        len(tr["curve"]), kelvin(max(mireds)), kelvin(min(mireds)), tr["min_brightness"], tr["max_brightness"],
        round(tr["update_ms"] / 1000), datetime.datetime.fromtimestamp(curve_end(tr)).strftime("%a %H:%M")))


def _device(dev_id):
    try:
        return indigo.devices[int(dev_id)]
    except Exception:
        return None


def startup_summary(pref_folder):
    """One line for the plugin's startup information."""
    devices = list(indigo.devices.iter("self." + DEVICE_TYPE))
    if not devices:
        return "none"
    lights = [d for d in map(_device, {l for dev in devices if dev.enabled for l in AdaptiveLighting.device_lights(dev)})
              if d is not None]
    in_home = sum(1 for d in lights if AdaptiveLighting.has_home_switch(d))
    offsets = sum(1 for d in lights if AdaptiveLighting.light_offset(d))
    try:
        with open(os.path.join(pref_folder, "adaptive", "paused.json")) as f:
            saved = json.load(f)
        paused = len(saved.get("paused", saved) if isinstance(saved, dict) else {})
    except Exception:
        paused = 0
    schedules = 0
    for d in lights:
        try:
            with open(os.path.join(pref_folder, "adaptive", "{}.json".format(d.id))) as f:
                schedules += 1
        except Exception:
            pass
    shifts = []
    for dev in devices:
        s = AdaptiveLighting.settings(dev)
        parts = [label.format(s[key]) for key, label in (("shift", "{:+d} K"), ("warm_end", "warm end {:+d} K"),
                                                          ("cool_end", "cool end {:+d} K")) if s[key]]
        if dev.enabled and parts:
            shifts.append("{} {}".format(dev.name, " ".join(parts)))
    return "{} device{} ({} enabled), {} light{} ({} in HomeKit, {} on in Home){}{}{}".format(
        len(devices), "" if len(devices) == 1 else "s", sum(1 for d in devices if d.enabled), len(lights),
        "" if len(lights) == 1 else "s", in_home, schedules,
        ", {} with an offset".format(offsets) if offsets else "", ", {} paused".format(paused) if paused else "",
        ", offset for all lights: " + ", ".join(shifts) if shifts else "")


########################################
## A published light's Adaptive Lighting characteristics

class AdaptiveLight:
    """Attached to a published light (HueLightBulb) whose Indigo device is in an Adaptive Lighting device."""

    def __init__(self, manager, accessory, service):
        self.manager = manager
        self.accessory = accessory
        self.light_id = accessory.indigodeviceid
        self.transition = manager.load_transition(self.light_id)
        iid = accessory.iid_manager.get_iid
        supported = tlv_encode((0x01, [
            tlv_encode((0x01, write_uint(iid(accessory.Brightness))), (0x02, 0x01)),             ## brightness
            tlv_encode((0x01, write_uint(iid(accessory.char_color_temp))), (0x02, 0x02)),        ## colour temperature
        ]))
        service.configure_char("SupportedTransitionConfiguration", value=base64.b64encode(supported).decode("ascii"))
        self.char_control = service.configure_char("TransitionControl", setter_callback=self.control_write,
                                                   getter_callback=self.control_read)
        self.char_count = service.configure_char("ActiveTransitionCount", value=1 if self.transition else 0)
        manager.hooks[self.light_id] = self
        if self.transition:   ## kept across a restart: apply once the bridge is up (not while it's being built)
            manager.apply_soon(self.light_id)

    @property
    def name(self):
        return self.accessory.display_name

    def control_read(self):
        _dbg("%s: Home read the schedule status (%s)", self.name, "active" if self.transition else "none")
        return base64.b64encode(status_response(self.transition)).decode("ascii")

    def control_write(self, value):
        """Home starts, renews or ends Adaptive Lighting. Answers with the transition's status."""
        data = tlv_decode(base64.b64decode(value or ""))
        _dbg("%s: Home wrote TransitionControl (%d bytes): %s", self.name, len(base64.b64decode(value or "")),
             ", ".join({TC_READ: "read schedule", TC_UPDATE: "update schedule"}.get(t, "type %d" % t) for t in data))
        response = b""
        if TC_READ in data:
            iid = read_uint(tlv_decode(data[TC_READ]).get(CFG_IID))
            _dbg("%s: Home asked for the schedule of characteristic %s: %s", self.name, iid,
                 "sent" if self.transition and self.transition["iid"] == iid else "none")
            if self.transition and self.transition["iid"] == iid:
                response += read_response(self.transition)
        if TC_UPDATE in data:
            config = tlv_decode(tlv_decode(data[TC_UPDATE])[UPDATE_CONFIG])
            if not config.get(CFG_UNKNOWN_3):
                _dbg("%s: Home's update has no curve: Adaptive Lighting off", self.name)
            transition = decode_update(config)
            if transition is None:
                self.end("Home turned Adaptive Lighting off")
                response += tlv_encode((TC_UPDATE, b""))
            else:
                renewed = self.transition is not None
                self.transition = transition
                self.manager.save_transition(self.light_id, transition)
                self.char_count.set_value(1)
                logger.info("{}: Adaptive Lighting {} by Home: {}".format(self.name, "renewed" if renewed else "turned on", summary(transition)))
                _dbg("%s: schedule id %s, started %s, notify threshold %d s, brightness characteristic %s:\n%s", self.name,
                     transition["id"][:8], datetime.datetime.fromtimestamp(transition["start_ms"] / 1000).strftime("%Y-%m-%d %H:%M:%S"),
                     transition["notify_ms"] // 1000, transition["adjust_iid"], curve_table(transition))
                response += tlv_encode((TC_UPDATE, status_response(transition, 0)))
                _dbg("%s: answered Home (%d bytes), ActiveTransitionCount 1", self.name, len(response))
            self.manager.refresh_light(self.light_id)
        return base64.b64encode(response).decode("ascii")

    def end(self, why):
        """Adaptive Lighting off for this light, and Home told so."""
        if self.transition is None:
            return
        self.transition = None
        self.manager.save_transition(self.light_id, None)
        self.char_count.set_value(0)
        logger.info("{}: {}".format(self.name, why))
        _dbg("%s: ActiveTransitionCount 0 sent to Home", self.name)
        self.manager.refresh_light(self.light_id)

    def manual_change(self):
        """Home (or Siri) set this light's colour or colour temperature: as a real bulb, Adaptive Lighting ends."""
        self.end("colour changed in Home - Adaptive Lighting off for this light")


########################################
## The devices

class AdaptiveLighting:
    """All HomeKitLink Adaptive Lighting devices: their lights, Home's schedules and the device states."""

    def __init__(self, plugin):
        self.plugin = plugin
        self.folder = os.path.join(plugin.pluginprefDirectory, "adaptive")
        self.devices = set()   ## running Adaptive Lighting device ids
        self.hooks = {}        ## light id -> AdaptiveLight (published lights advertising it)
        self._timer = None
        self._lock = threading.RLock()
        self.paused = {}       ## light id -> {"why", "until_off"}: changed elsewhere (until turned off) or a Pause action (until Resume)
        self.sent = {}         ## light id -> (K, time) last sent
        self.watched = set()   ## light ids in running devices (plugin.deviceUpdated passes their changes)
        self._last_states = {}
        self._pending = set()  ## device ids with an apply_soon waiting
        self._dim_timers = {}  ## light id -> Timer: a brightness change is applied 1.5 s after the last one
        self._load_paused()

    ## Which lights
    @staticmethod
    def device_lights(dev):
        return [int(x) for x in (dev.pluginProps.get("lights") or []) if str(x).isdigit()]

    def wants_light(self, light_id):
        """A published light is in an enabled Adaptive Lighting device: it offers Adaptive Lighting in Home."""
        try:
            for dev in indigo.devices.iter("self." + DEVICE_TYPE):
                if dev.enabled and int(light_id) in self.device_lights(dev):
                    return True
        except Exception:
            logger.debug("Adaptive: wants_light failed", exc_info=True)
        return False

    def attach(self, accessory, service):
        try:
            return AdaptiveLight(self, accessory, service)
        except Exception:
            logger.exception("{}: couldn't add Adaptive Lighting".format(accessory.display_name))
            return None

    @staticmethod
    def has_home_switch(dev):
        """A light in HomeKit with colour temperature: Home offers it Adaptive Lighting."""
        return bool(dev.pluginProps.get("HomeKit_publishDevice", False)) and bool(getattr(dev, "supportsWhiteTemperature", False))

    def config_values(self, values):
        """The device's dialog: Show lights not in HomeKit is ticked already if it has any; the lights' saved offsets."""
        lights = [int(x) for x in (values.get("lights") or []) if str(x).isdigit()]
        if "showIndigoLights" not in values:
            values["showIndigoLights"] = any(d is not None and not self.has_home_switch(d) for d in map(_device, lights))
        offsets = ["{} {:+d} K".format(d.name, self.light_offset(d)) for d in map(_device, lights)
                   if d is not None and self.light_offset(d)]
        values["offsetSummary"] = ", ".join(offsets) if offsets else "None"
        return values

    def light_list(self, dev_id, values=None):
        """Lights for the device's list: those with Home's Adaptive Lighting switch, and with Show lights not in HomeKit
        also every other Indigo light with colour temperature (or warm and cool white channels)."""
        show_all = str((values or {}).get("showIndigoLights", False)).lower() == "true"
        taken = {}
        for dev in indigo.devices.iter("self." + DEVICE_TYPE):
            if dev.id != dev_id:
                for light in self.device_lights(dev):
                    taken[light] = dev.name
        lights = []
        for dev in indigo.devices.iter("indigo.dimmer"):
            temperature = getattr(dev, "supportsWhiteTemperature", False)
            if not temperature and not getattr(dev, "supportsTwoWhiteLevels", False):
                continue
            home = self.has_home_switch(dev)
            if not home and not show_all:
                continue
            label = dev.name + ("" if home else "  (Indigo only{})".format("" if temperature else ", warm/cool white"))
            if dev.id in taken:
                label += "  - in '{}'".format(taken[dev.id])
            lights.append((str(dev.id), label))
        return sorted(lights, key=lambda x: x[1].lower())

    def validate(self, values, dev_id):
        errors = indigo.Dict()
        if "offsetSummary" in values:
            del values["offsetSummary"]   ## shown only, not a setting
        chosen = [int(x) for x in (values.get("lights") or []) if str(x).isdigit()]
        for key, low, high in (("warmest", 1500, 10000), ("coolest", 1500, 10000), ("shift", -3000, 3000), ("warmEnd", -3000, 3000), ("coolEnd", -3000, 3000),
                               ("minChange", 1, 2000), ("twoWhiteWarm", 1500, 10000), ("twoWhiteCool", 1500, 10000)):
            try:
                if not low <= float(values.get(key, 0) or 0) <= high:
                    raise ValueError
            except (TypeError, ValueError):
                errors[key] = "A number from {} to {}.".format(low, high)
        if not errors and float(values.get("warmest")) >= float(values.get("coolest")):
            errors["coolest"] = "Coolest must be higher than warmest."
        show_all = str(values.get("showIndigoLights", False)).lower() == "true"
        if not chosen:
            errors["lights"] = "Choose at least one light."
        elif not show_all and any(d is not None and not self.has_home_switch(d) for d in map(_device, chosen)):
            errors["showIndigoLights"] = "Some chosen lights aren't in HomeKit: tick this to keep them."
        elif not any(d is not None and self.has_home_switch(d) for d in map(_device, chosen)):
            errors["lights"] = "Choose at least one light in HomeKit: Home's schedule comes from its Adaptive Lighting switch."
        else:
            for dev in indigo.devices.iter("self." + DEVICE_TYPE):
                if dev.id != dev_id:
                    both = set(chosen) & set(self.device_lights(dev))
                    if both:
                        errors["lights"] = "{} is already in '{}': a light can be in only one Adaptive Lighting device.".format(
                            indigo.devices[both.pop()].name, dev.name)
                        break
        return (False, values, errors) if errors else (True, values)

    ## Device lifecycle
    def device_start(self, dev):
        dev.stateListOrDisplayStateIdChanged()
        self.devices.add(dev.id)
        self._restart_changed_bridges()
        self.refresh_device(dev.id)
        self._start_timer()

    def device_stop(self, dev):
        self.devices.discard(dev.id)
        self._last_states.pop(dev.id, None)
        self.watched = set(self._all_lights())

    def _restart_changed_bridges(self):
        """Published lights added to (or removed from) a device need their bridge restarted to offer (or stop
        offering) Adaptive Lighting in Home."""
        if self.plugin.pluginStartingUp:
            return
        bridges = {}
        for light_id in set(self._all_lights()) | set(self.hooks):
            try:
                light = indigo.devices[light_id]
            except Exception:
                continue
            if not light.pluginProps.get("HomeKit_publishDevice", False) or not getattr(light, "supportsWhiteTemperature", False):
                continue
            if self.wants_light(light_id) != (light_id in self.hooks):
                _dbg("%s: %s Adaptive Lighting: its bridge restarts", light.name, "adds" if self.wants_light(light_id) else "removes")
                bridges[light.pluginProps.get("HomeKit_bridgeUniqueID", 99)] = light.name
        for uid, name in bridges.items():
            bridge_dev, driver = self.plugin._bridge_for_uid(uid)
            if bridge_dev is not None:
                self.plugin._restart_bridge(bridge_dev, driver, "to change Adaptive Lighting on '{}'".format(name))

    def _all_lights(self):
        lights = []
        for dev in indigo.devices.iter("self." + DEVICE_TYPE):
            if dev.enabled:
                lights.extend(self.device_lights(dev))
        return lights

    def device_for_light(self, light_id):
        for dev_id in list(self.devices):
            try:
                dev = indigo.devices[dev_id]
            except Exception:
                continue
            if int(light_id) in self.device_lights(dev):
                return dev
        return None

    ## Schedules, kept across restarts (Home renews them about once a day)
    def _path(self, light_id):
        return os.path.join(self.folder, "{}.json".format(int(light_id)))

    @staticmethod
    def _name(light_id):
        try:
            return indigo.devices[int(light_id)].name
        except Exception:
            return "Light {}".format(light_id)

    def load_transition(self, light_id):
        try:
            with open(self._path(light_id)) as f:
                tr = json.load(f)
            _dbg("%s: schedule from %s kept across the restart%s", self._name(light_id),
                 datetime.datetime.fromtimestamp(tr["received"]).strftime("%Y-%m-%d %H:%M"),
                 "" if curve_end(tr) > time.time() else " (ended: repeated by time of day until Home renews it)")
            return tr
        except FileNotFoundError:
            return None
        except Exception:
            logger.debug("Adaptive: couldn't read the schedule for {}".format(light_id), exc_info=True)
            return None

    def save_transition(self, light_id, tr):
        try:
            if tr is None:
                if os.path.exists(self._path(light_id)):
                    os.remove(self._path(light_id))
                return
            os.makedirs(self.folder, exist_ok=True)
            with open(self._path(light_id) + ".tmp", "w") as f:
                json.dump(tr, f)
            os.replace(self._path(light_id) + ".tmp", self._path(light_id))
        except Exception:
            logger.exception("Adaptive: couldn't save the schedule for {}".format(light_id))

    ## Settings (the device's dialog)
    @staticmethod
    def settings(dev):
        props = dev.pluginProps

        def num(key, default):
            try:
                return int(float(props.get(key, default)))
            except (TypeError, ValueError):
                return default
        return {"warmest": num("warmest", 2000), "coolest": num("coolest", 6500), "shift": num("shift", 0),
                "warm_end": num("warmEnd", 0), "cool_end": num("coolEnd", 0),
                "min_change": max(1, num("minChange", 50)), "use_brightness": bool(props.get("useBrightness", True)),
                "two_warm": num("twoWhiteWarm", 2700), "two_cool": num("twoWhiteCool", 6500)}

    ## Applying Home's schedule to the lights
    def _home_schedule(self, dev):
        """A published light's schedule while it has Adaptive Lighting on in Home, or None. Indigo-only lights follow
        it: with none on in Home, they stop too."""
        for light_id in self.device_lights(dev):
            hook = self.hooks.get(light_id)
            if hook is not None and hook.transition:
                return hook.transition
        return None

    @staticmethod
    def _target(tr, brightness, s, offset=0):
        """(Home's K, K to send, Warm/Cool end adjustment, K before Warmest/Coolest) for a brightness (and a light's
        offset), or Nones past the schedule's end."""
        level = brightness if s["use_brightness"] else tr["max_brightness"]
        mired = curve_mired(tr, level)
        if not mired:
            return None, None, 0, None
        home_k = kelvin(mired)
        ends = end_adjustment(home_k, *curve_range(tr, level), s["warm_end"], s["cool_end"])
        wanted = home_k + s["shift"] + ends + offset
        return home_k, max(s["warmest"], min(s["coolest"], wanted)), ends, wanted

    @staticmethod
    def _two_white(k, s):
        """Warm and cool white levels for K on a light with two white channels (whiteLevel warm, whiteLevel2 cool),
        the stronger at 100. Their brightness is the light's own (Aeotec: a master level over the channel levels),
        so dimming never changes the mix."""
        span = max(1, s["two_cool"] - s["two_warm"])
        cool = max(0.0, min(1.0, (k - s["two_warm"]) / span))
        warm = 1.0 - cool
        scale = 100.0 / max(warm, cool)
        return int(round(warm * scale)), int(round(cool * scale))

    def _send(self, light, k, s, why):
        try:
            if getattr(light, "supportsWhiteTemperature", False):
                indigo.dimmer.setColorLevels(light.id, whiteTemperature=k, suppressLogging=True)
                _dbg("%s: sent %d K (%s)", light.name, k, why)
            elif getattr(light, "supportsTwoWhiteLevels", False):
                warm, cool = self._two_white(k, s)
                if any((light.states.get(c) or 0) > 0 for c in ("redLevel", "greenLevel", "blueLevel")):
                    indigo.dimmer.setColorLevels(light.id, redLevel=0, greenLevel=0, blueLevel=0, whiteLevel=warm,
                                                 whiteLevel2=cool, suppressLogging=True)
                    _dbg("%s: sent %d K as warm %d%% / cool %d%%, colour off (%s)", light.name, k, warm, cool, why)
                else:
                    indigo.dimmer.setColorLevels(light.id, whiteLevel=warm, whiteLevel2=cool, suppressLogging=True)
                    _dbg("%s: sent %d K as warm %d%% / cool %d%% (%s)", light.name, k, warm, cool, why)
            else:
                return
            self.sent[light.id] = (k, time.time())
        except Exception as exc:
            logger.warning("Adaptive Lighting: couldn't set the colour temperature of '{}': {}".format(light.name, exc))

    def apply(self, dev_id, force=(), only=None):
        """Send the schedule to the device's lights that follow it and are on (force: send even if within the minimum
        change, e.g. a light just turned on), then update the device's states. only: log just these lights (a light's
        own change); the others are still counted."""
        with self._lock:
            try:
                dev = indigo.devices[dev_id]
            except Exception:
                return
            if not dev.enabled or dev_id not in self.devices:
                return
            s = self.settings(dev)
            home_tr = self._home_schedule(dev)
            lights = self.device_lights(dev)
            self.watched.update(lights)
            following, paused, sent_any, shown, off, waiting = 0, [], False, None, [], []
            for light_id in lights:
                try:
                    light = indigo.devices[light_id]
                except Exception:
                    continue
                quiet = only is not None and light_id not in only
                hook = self.hooks.get(light_id)
                if hook is not None:   ## in HomeKit: follows its own switch in Home
                    tr = hook.transition
                    if tr is not None:
                        self._check_renewal(hook)
                    if tr is None:
                        if not quiet:
                            _dbg("%s: Adaptive Lighting off in Home - not changed", light.name)
                        continue
                else:                  ## Indigo only: follows Home while a published light has it on
                    tr = home_tr
                    if tr is None:
                        waiting.append(light.name)
                        continue
                if light_id in self.paused:
                    paused.append(light.name)
                    if not quiet:
                        _dbg("%s: paused (%s) until %s", light.name, self.paused[light_id]["why"],
                             "it's turned off" if self.paused[light_id]["until_off"] else "resumed")
                    continue
                following += 1
                if not light.enabled or not light.onState:
                    if not quiet:
                        off.append(light.name)
                    continue
                offset = self.light_offset(light)
                home_k, k, ends, wanted = self._target(tr, light.brightness, s, offset)
                if k is None:
                    if not quiet:
                        _dbg("%s: Home's schedule has ended - not changed", light.name)
                    continue
                shown = shown or self._target(tr, tr["max_brightness"], s)[:2]
                last = self.sent.get(light_id)
                if light_id not in force and last and abs(k - last[0]) < s["min_change"]:
                    if not quiet:
                        _dbg("%s: %d K (Home %d K at %d%%) is within %d K of the last sent %d K - not sent",
                             light.name, k, home_k, light.brightness, s["min_change"], last[0])
                    continue
                self._send(light, k, s, "Home {} K at {}% brightness{}{}{}{}".format(
                    home_k, light.brightness, ", offset for all lights {:+d} K".format(s["shift"]) if s["shift"] else "",
                    ", warm/cool end {:+d} K".format(ends) if ends else "",
                    ", light's offset {:+d} K".format(offset) if offset else "",
                    ", limited" if k != wanted else ""))
                sent_any = True
            if off:
                _dbg("Off - not changed: %s", ", ".join(off))
            if waiting and only is None:
                _dbg("No light in HomeKit has Adaptive Lighting on in Home (yet) - not changed: %s", ", ".join(waiting))
            states = {"lightsFollowing": following, "lightsPaused": len(paused), "pausedLights": ", ".join(paused),
                      "offsetLights": ", ".join("{} {:+d} K".format(d.name, self.light_offset(d)) for d in map(_device, lights)
                                                if d is not None and self.light_offset(d))}
            if home_tr is not None:
                states["scheduleReceived"] = datetime.datetime.fromtimestamp(home_tr["received"]).strftime("%Y-%m-%d %H:%M")
            if shown:
                states["homeColorTemperature"], states["colorTemperature"] = shown
            if sent_any:
                states["lastUpdate"] = datetime.datetime.now().strftime("%H:%M:%S")
            if home_tr is None and not any(l in self.hooks for l in lights):
                states["status"] = "No light in HomeKit: publish one, then turn Adaptive Lighting on in Home"
            elif home_tr is None:
                states["status"] = "Off in Home"
            elif shown is None and not following:
                states["status"] = "All lights paused" if paused else "Waiting"
            else:
                states["status"] = "Active: {} light{}{}{}".format(
                    following, "" if following == 1 else "s", " ({} paused)".format(len(paused)) if paused else "",
                    ", {} K".format(shown[1]) if shown else "")
            self._update_states(dev, states)

    def _check_renewal(self, hook):
        """Home renews a schedule about once a day, before it ends. If it hasn't, say so once (it's repeated)."""
        tr = hook.transition
        if curve_end(tr) <= time.time() and not tr.get("overdue_logged"):
            tr["overdue_logged"] = True
            logger.info("Adaptive Lighting: Home hasn't renewed the schedule for '{}' (ended {}) - repeating it by time of "
                        "day until it does. Check the home hub is on.".format(
                            hook.name, datetime.datetime.fromtimestamp(curve_end(tr)).strftime("%a %H:%M")))

    def _update_states(self, dev, states):
        last = self._last_states.setdefault(dev.id, {})
        changed = [{"key": k, "value": v} for k, v in states.items() if last.get(k) != v]
        if not changed:
            return
        try:
            dev.updateStatesOnServer(changed)
            last.update(states)
        except Exception:
            logger.debug("Adaptive: state update failed", exc_info=True)

    def apply_soon(self, light_id, delay=5):
        """Apply a light's device in a few seconds: once, however many of its lights ask (e.g. as bridges start)."""
        dev = self.device_for_light(light_id)
        if dev is None or dev.id in self._pending:
            return
        self._pending.add(dev.id)

        def run(dev_id=dev.id):
            self._pending.discard(dev_id)
            self.apply(dev_id)
        timer = threading.Timer(delay, run)
        timer.daemon = True
        timer.start()

    def refresh_light(self, light_id):
        dev = self.device_for_light(light_id)
        if dev is not None:
            self.apply(dev.id)

    def refresh_device(self, dev_id):
        self.apply(dev_id)

    ## A light changed in Indigo
    def light_changed(self, old, new):
        """Turned on: gets the schedule at once. Turned off: a paused light follows again. Its colour or colour
        temperature changed by anything but HomeKitLink (Indigo, a switch, the Hue app): paused until it's turned off."""
        dev = self.device_for_light(new.id)
        if dev is None:
            return
        with self._lock:
            if old.onState and not new.onState:
                pause = self.paused.get(new.id)
                if pause and pause["until_off"]:
                    self.paused.pop(new.id)
                    self._save_paused()
                    logger.info("Adaptive Lighting: '{}' turned off - it follows the schedule again when turned on".format(new.name))
                else:
                    _dbg("%s: turned off%s", new.name, " (stays paused until resumed)" if pause else "")
                self.sent.pop(new.id, None)
                self.apply(dev.id)
                return
            if new.onState and not old.onState:
                why = self._colour_on(old, new)
                if why:   ## turned on straight into a colour (e.g. a scene): it isn't a resume
                    self.paused[new.id] = {"why": why, "until_off": True}
                    self._save_paused()
                    logger.info("Adaptive Lighting: '{}' turned on {} - paused until it's turned off".format(new.name, why))
                    _dbg("%s: before: %s. After: %s", new.name, self._colour_states(old), self._colour_states(new))
                    self.apply(dev.id, only={new.id})
                    return
                _dbg("%s: turned on - sending the schedule now", new.name)
                self.apply(dev.id, force={new.id}, only={new.id})
                return
            if not new.onState:
                return
            if new.id in self.paused:
                if old.brightness != new.brightness:
                    _dbg("%s: brightness %s%% -> %s%% - paused (%s), not changed", new.name, old.brightness,
                         new.brightness, self.paused[new.id]["why"])
                return
            why = self._manual_change(old, new)
            if why:
                _dbg("%s: %s. Before: %s. After: %s", new.name, why, self._colour_states(old), self._colour_states(new))
            if why:
                self.paused[new.id] = {"why": why, "until_off": True}
                self._save_paused()
                logger.info("Adaptive Lighting: '{}' {} - paused until it's turned off".format(new.name, why))
                self.apply(dev.id, only={new.id})
            elif old.brightness != new.brightness:
                _dbg("%s: brightness %s%% -> %s%% - not a pause; colour temperature follows Home's brightness adjustment "
                     "in 1.5 s", new.name, old.brightness, new.brightness)
                self._apply_after_dim(dev.id, new.id)

    ## Light offsets: saved on each light, always applied until reset
    @staticmethod
    def light_offset(light):
        try:
            return int(light.pluginProps.get(OFFSET_KEY, 0) or 0)
        except (TypeError, ValueError):
            return 0

    def set_offset(self, light_id, offset):
        """Save (or with None/0 remove) a light's offset on the light device."""
        light = _device(light_id)
        if light is None:
            return False
        props = light.pluginProps
        if offset:
            props[OFFSET_KEY] = int(offset)
        elif OFFSET_KEY in props:
            del props[OFFSET_KEY]
        else:
            return True
        try:
            light.replacePluginPropsOnServer(props)
            return True
        except Exception:
            logger.exception("Adaptive Lighting: couldn't save the offset of '{}'".format(light.name))
            return False

    def offset_lights(self, dev_id, for_reset=False):
        """Offsets menu / action: the device's lights, each with its offset; for reset also All lights with an offset."""
        dev = _device(dev_id)
        lights = [d for d in map(_device, self.device_lights(dev) if dev else []) if d is not None]
        items = sorted(((str(d.id), "{} ({})".format(d.name, "{:+d} K".format(self.light_offset(d)) if self.light_offset(d) else "no offset"))
                        for d in lights), key=lambda x: x[1].lower())
        with_offset = sum(1 for d in lights if self.light_offset(d))
        if for_reset and with_offset:
            items.insert(0, ("all", "All lights with an offset ({})".format(with_offset)))
        return items or [("none", "No lights")]

    def set_light_offset(self, dev_id, light, offset):
        """Set a light's offset (K from Home's schedule; 0 removes it), or with light "all" and 0, remove them all.
        Saved on the light and always applied; lights that are on change at once."""
        dev = _device(dev_id)
        if dev is None or light in (None, "", "none"):
            logger.warning("Adaptive Lighting offset: choose an Adaptive Lighting device and a light")
            return False
        try:
            offset = int(round(float(offset or 0)))
        except (TypeError, ValueError):
            logger.warning("Adaptive Lighting offset: '{}' isn't a number of K (e.g. -500)".format(offset))
            return False
        if light == "all" and offset:
            logger.warning("Adaptive Lighting offset: for all lights use the device's Offset for all lights setting")
            return False
        ids = self.device_lights(dev) if light == "all" else [int(light)]
        changed = []
        with self._lock:
            for light_id in ids:
                d = _device(light_id)
                if d is None or light_id not in self.device_lights(dev):
                    continue
                before = self.light_offset(d)
                if before == offset:
                    continue
                if self.set_offset(light_id, offset or None):
                    changed.append("{} {}".format(d.name, "{:+d} K".format(offset) if offset else "no offset")
                                   + (" (was {:+d} K)".format(before) if before else ""))
                    self.sent.pop(light_id, None)
            logger.info("Adaptive Lighting '{}': light offset{} {}".format(
                dev.name, "s" if len(changed) != 1 else "", ", ".join(changed) if changed else "unchanged"))
            self.apply(dev.id, force=set(ids))
        return True

    def _apply_after_dim(self, dev_id, light_id, delay=1.5):
        """A brightness change: apply after a moment (restarted by each further change). Hue reports a colour change's
        brightness first; if the colour follows, the light is paused by then and nothing is sent. A dimmer slider
        sends one colour temperature when it stops, not one per step."""
        old = self._dim_timers.pop(light_id, None)
        if old is not None:
            old.cancel()

        def run():
            self._dim_timers.pop(light_id, None)
            if light_id in self.paused:
                _dbg("%s: paused since its brightness changed - not changed", self._name(light_id))
                return
            self.apply(dev_id, only={light_id})
        timer = threading.Timer(delay, run)
        timer.daemon = True
        self._dim_timers[light_id] = timer
        timer.start()

    ## Pauses are kept across restarts
    def _paused_path(self):
        return os.path.join(self.folder, "paused.json")

    def _load_paused(self):
        try:
            with open(self._paused_path()) as f:
                saved = json.load(f)
            if "paused" in saved:   ## 0.8.75 testing kept offsets here: move them to the lights
                for k, v in saved.get("offsets", {}).items():
                    self.set_offset(int(k), int(v))
                    logger.info("Adaptive Lighting: offset {:+d} K saved on '{}'".format(int(v), self._name(k)))
                self.paused = {int(k): v for k, v in saved["paused"].items()}
                self._save_paused()
                return
            self.paused = {int(k): v for k, v in saved.items()}
            if self.paused:
                _dbg("Pauses kept across the restart: %s", ", ".join(
                    "{} ({})".format(self._name(k), v["why"]) for k, v in self.paused.items()))
        except FileNotFoundError:
            pass
        except Exception:
            logger.debug("Adaptive: couldn't read pauses", exc_info=True)

    def _save_paused(self):
        try:
            os.makedirs(self.folder, exist_ok=True)
            with open(self._paused_path() + ".tmp", "w") as f:
                json.dump(self.paused, f)
            os.replace(self._paused_path() + ".tmp", self._paused_path())
        except Exception:
            logger.debug("Adaptive: couldn't save pauses", exc_info=True)

    ## Pause and Resume actions
    def action_lights(self, dev_id):
        dev = _device(dev_id)
        lights = [(str(l), d.name) for d in map(_device, self.device_lights(dev) if dev else []) if d is not None
                  for l in [d.id]]
        return [("all", "All lights")] + sorted(lights, key=lambda x: x[1].lower())

    def pause(self, dev_id, light=None):
        """Pause all the device's lights, or one, until a Resume action (turning it off doesn't resume it)."""
        dev = _device(dev_id)
        if dev is None:
            return
        with self._lock:
            ids = self.device_lights(dev) if light in (None, "", "all") else [int(light)]
            for light_id in ids:
                self.paused[light_id] = {"why": "Pause action", "until_off": False}
            self._save_paused()
            logger.info("Adaptive Lighting '{}': paused {} until resumed".format(
                dev.name, "all lights" if light in (None, "", "all") else "'{}'".format(self._name(light))))
            self.apply(dev.id)

    def resume(self, dev_id, light=None):
        """Resume all the device's lights, or one: those on get the schedule at once."""
        dev = _device(dev_id)
        if dev is None:
            return
        with self._lock:
            ids = self.device_lights(dev) if light in (None, "", "all") else [int(light)]
            resumed = {l for l in ids if self.paused.pop(l, None) is not None}
            self._save_paused()
            logger.info("Adaptive Lighting '{}': resumed {}{}".format(
                dev.name, "all lights" if light in (None, "", "all") else "'{}'".format(self._name(light)),
                "" if resumed else " (none was paused)"))
            for light_id in resumed:
                self.sent.pop(light_id, None)
            self.apply(dev.id, force=resumed)

    @staticmethod
    def _colour_on(old, new):
        """A light turned on in a different colour from the one it had when it went off (e.g. a scene turning it on
        in red), or None. Coming back as it was (Hue bulbs remember their last colour) is a resume."""
        o, n = old.states, new.states
        if getattr(new, "supportsWhiteTemperature", False) and "colorMode" in n:
            mode = str(n.get("colorMode") or "").lower()
            if mode not in ("ct", "") and (mode != str(o.get("colorMode") or "").lower()
                                           or abs((n.get("hue") or 0) - (o.get("hue") or 0)) > 5
                                           or abs((n.get("saturation") or 0) - (o.get("saturation") or 0)) > 5):
                return "in a colour ({})".format(mode)
        elif getattr(new, "supportsTwoWhiteLevels", False):
            rgb = [n.get(c) or 0 for c in ("redLevel", "greenLevel", "blueLevel")]
            if sum(rgb) > 0 and rgb != [o.get(c) or 0 for c in ("redLevel", "greenLevel", "blueLevel")]:
                return "in a colour"
        return None

    @staticmethod
    def _colour_states(dev):
        return ", ".join("{} {}".format(k, dev.states.get(k)) for k in
                         ("brightnessLevel", "colorMode", "whiteTemperature", "hue", "saturation", "redLevel",
                          "greenLevel", "blueLevel", "whiteLevel", "whiteLevel2") if k in dev.states)

    def _manual_change(self, old, new):
        """Why a change wasn't HomeKitLink's own (colour or temperature set elsewhere), or None."""
        last = self.sent.get(new.id)
        since = time.time() - last[1] if last is not None else None
        ## Hue reports a sent temperature within ~0.1 s; Z-Wave white levels can take a few seconds
        recent = since is not None and since < 3
        recent_zwave = since is not None and since < 10
        o, n = old.states, new.states
        if getattr(new, "supportsWhiteTemperature", False):
            if "colorMode" in n and n.get("colorMode") != o.get("colorMode") and str(n.get("colorMode")).lower() not in ("ct", ""):
                return "set to a colour ({})".format(n.get("colorMode"))
            if n.get("whiteTemperature") != o.get("whiteTemperature"):
                value = n.get("whiteTemperature") or 0
                if last is not None and abs(value - last[0]) <= max(100, last[0] * 0.03):
                    _dbg("%s: now %s K - HomeKitLink's own (%d K sent)", new.name, value, last[0])
                    return None
                if recent:
                    _dbg("%s: now %s K %.1f s after sending %d K - taken as HomeKitLink's own", new.name, value, since, last[0])
                    return None
                return "colour temperature changed elsewhere ({} K -> {} K)".format(o.get("whiteTemperature"), value)
        elif getattr(new, "supportsTwoWhiteLevels", False):
            rgb = lambda st: sum((st.get(c) or 0) for c in ("redLevel", "greenLevel", "blueLevel"))
            if rgb(n) > 0 and rgb(o) == 0:
                return "set to a colour"
            ow, oc, nw, nc = (o.get("whiteLevel") or 0), (o.get("whiteLevel2") or 0), (n.get("whiteLevel") or 0), (n.get("whiteLevel2") or 0)
            if (ow, oc) != (nw, nc) and not recent_zwave and (ow + oc) and (nw + nc):
                ## the mix changed, not just the brightness (dimming scales both; whole-% rounding at low levels allowed for)
                allowed = 0.05 + 1.0 / min(ow + oc, nw + nc)
                if abs(ow / (ow + oc) - nw / (nw + nc)) > allowed:
                    return "white mix changed elsewhere (warm {}/cool {} -> {}/{})".format(ow, oc, nw, nc)
                _dbg("%s: white levels %s/%s -> %s/%s - a brightness change, not a pause", new.name, ow, oc, nw, nc)
        return None

    def _start_timer(self):
        if self._timer is not None:
            return

        def tick():
            while True:
                time.sleep(60)
                for dev_id in list(self.devices):
                    try:
                        self.apply(dev_id)
                    except Exception:
                        logger.exception("Adaptive Lighting update failed")
        self._timer = threading.Thread(target=tick, daemon=True, name="HKLS-adaptive")
        self._timer.start()
