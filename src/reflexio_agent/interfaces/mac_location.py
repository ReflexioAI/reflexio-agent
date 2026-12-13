"""Build a signed, dockless Core Location client with macOS's script compiler."""

import plistlib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

# The browser permission reported by Electron does not request macOS authorization.
# Keep the delegate alive and wait for the user's decision before requesting a fix.
SCRIPT = """
ObjC.import("CoreLocation");
ObjC.import("AppKit");
ObjC.bindFunction("getppid", ["int", []]);
function position() {
  const parent = $.NSRunningApplication.runningApplicationWithProcessIdentifier($.getppid());
  if (!parent || parent.bundleIdentifier.js !== "ai.reflexio.agent") return {code: 1};
  let result;
  ObjC.registerSubclass({
    name: "ReflexioLocationDelegate",
    protocols: ["CLLocationManagerDelegate"],
    methods: {
      "locationManager:didUpdateLocations:": {
        types: ["void", ["id", "id"]],
        implementation(manager, locations) {
          const fix = locations.lastObject;
          const {latitude, longitude} = fix.coordinate;
          const accuracy = Number(fix.horizontalAccuracy);
          result = accuracy < 0 ? {code: 2} : {coords: {
            latitude: +latitude.toFixed(2), longitude: +longitude.toFixed(2), accuracy
          }};
        }
      },
      "locationManager:didFailWithError:": {
        types: ["void", ["id", "id"]],
        implementation(manager, error) { result = {code: Number(error.code) === 1 ? 1 : 2}; }
      }
    }
  });
  const delegate = $.ReflexioLocationDelegate.alloc.init;
  const manager = $.CLLocationManager.alloc.init;
  manager.delegate = delegate;
  manager.desiredAccuracy = 1000;
  const wait = () => $.NSRunLoop.currentRunLoop.runUntilDate(
    $.NSDate.dateWithTimeIntervalSinceNow(0.1));
  const deadline = Date.now() + 45000;
  manager.requestWhenInUseAuthorization;
  while (Number(manager.authorizationStatus) === 0 && Date.now() < deadline) wait();
  if (![3, 4].includes(Number(manager.authorizationStatus))) return {code: 1};
  manager.requestLocation;
  const end = Date.now() + 15000;
  while (!result && Date.now() < end) wait();
  return result || {code: 3};
}
$.NSFileHandle.fileHandleWithStandardOutput.writeData(
  $(JSON.stringify(position())).dataUsingEncoding($.NSUTF8StringEncoding));
"""


def prepare(release: Path):
    bundle = release / "Reflexio Location.app"
    if bundle.exists():
        return
    with TemporaryDirectory(dir=release) as folder:
        app = Path(folder) / bundle.name
        subprocess.run(
            ["/usr/bin/osacompile", "-l", "JavaScript", "-o", app, "-e", SCRIPT],
            check=True,
            timeout=15,
        )
        info = app / "Contents/Info.plist"
        metadata = plistlib.loads(info.read_bytes())
        reason = "Find the nearby city for your Reflexio Agent profile."
        metadata.update(
            LSUIElement=True,
            CFBundleIdentifier="ai.reflexio.agent.location",
            NSLocationUsageDescription=reason,
            NSLocationWhenInUseUsageDescription=reason,
        )
        info.write_bytes(plistlib.dumps(metadata))
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", app], check=True, timeout=15)
        app.rename(bundle)
