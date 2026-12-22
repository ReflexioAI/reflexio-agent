#import <CoreLocation/CoreLocation.h>
#import <Foundation/Foundation.h>

// Electron provides these stable Node-API symbols. A source install needs
// the Mac SDK but no separate Node installation or matching V8 headers.
typedef void *Env;
typedef void *Value;
typedef Value (*Callback)(Env, void *);
extern int napi_create_function(Env, const char *, size_t, Callback, void *, Value *);
extern int napi_set_named_property(Env, Value, const char *, Value);
extern int napi_create_string_utf8(Env, const char *, size_t, Value *);
extern int napi_get_undefined(Env, Value *);

@interface ReflexioPosition : NSObject <CLLocationManagerDelegate>
@property(nonatomic, strong) CLLocationManager *manager;
@property(nonatomic, strong) NSDictionary *result;
@property(nonatomic) BOOL requested;
@end

@implementation ReflexioPosition
- (void)finish:(NSDictionary *)result {
    self.manager.delegate = nil;
    [self.manager stopUpdatingLocation];
    self.manager = nil;
    self.result = result;
}
- (void)locationManagerDidChangeAuthorization:(CLLocationManager *)manager {
    if (manager != self.manager) return;
    switch (manager.authorizationStatus) {
        case kCLAuthorizationStatusNotDetermined:
            [manager requestWhenInUseAuthorization];
            break;
        case kCLAuthorizationStatusAuthorizedAlways:
            if (!self.requested) {
                self.requested = YES;
                [manager requestLocation];
            }
            break;
        default:
            [self finish:@{@"code": @1}];
    }
}
- (void)locationManager:(CLLocationManager *)manager didFailWithError:(NSError *)error {
    if (manager == self.manager) [self finish:@{@"code": @(error.code == kCLErrorDenied ? 1 : 2)}];
}
- (void)locationManager:(CLLocationManager *)manager didUpdateLocations:(NSArray<CLLocation *> *)locations {
    if (manager != self.manager) return;
    CLLocation *fix = locations.lastObject;
    if (!fix || fix.horizontalAccuracy < 0 || !CLLocationCoordinate2DIsValid(fix.coordinate)) {
        [self finish:@{@"code": @2}];
        return;
    }
    [self finish:@{@"coords": @{
        @"latitude": @(round(fix.coordinate.latitude * 100) / 100),
        @"longitude": @(round(fix.coordinate.longitude * 100) / 100),
        @"accuracy": @(fix.horizontalAccuracy)
    }}];
}
@end

// Only the Electron main thread owns the manager. Read the rounded result
// on that same thread, without calling into V8 from a delegate callback.
static ReflexioPosition *active;
static Value cancel(Env env, void *info) {
    [active finish:nil];
    active = nil;
    Value value;
    napi_get_undefined(env, &value);
    return value;
}
static Value start(Env env, void *info) {
    Value value = cancel(env, info);
    active = [ReflexioPosition new];
    active.manager = [CLLocationManager new];
    active.manager.desiredAccuracy = kCLLocationAccuracyKilometer;
    active.manager.delegate = active;
    return value;
}
static Value readPosition(Env env, void *info) {
    Value value;
    if (!active.result) {
        napi_get_undefined(env, &value);
    } else {
        NSData *data = [NSJSONSerialization dataWithJSONObject:active.result options:0 error:nil];
        napi_create_string_utf8(env, data.bytes, data.length, &value);
    }
    return value;
}
Value napi_register_module_v1(Env env, Value exports) {
    const char *names[] = {"start", "read", "cancel"};
    Callback functions[] = {start, readPosition, cancel};
    for (int i = 0; i < 3; i++) {
        Value fn;
        napi_create_function(env, names[i], strlen(names[i]), functions[i], NULL, &fn);
        napi_set_named_property(env, exports, names[i], fn);
    }
    return exports;
}
