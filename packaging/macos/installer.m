// Pin this optional adapter to the Squirrel shipped with our Electron. Remove it
// when Electron offers interactive scheduling for its macOS installer.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#import <dlfcn.h>

@interface NSObject (InstallerSignal)
- (id)map:(id (^)(id))transform;
@end

static BOOL matches(Method method, const char *encoding) {
    return method && strcmp(method_getTypeEncoding(method), encoding) == 0;
}

id scheduledJob(id job) {
    if (![job isKindOfClass:NSDictionary.class] || job[@"ProcessType"]) return job;
    NSString *label = [NSBundle.mainBundle.bundleIdentifier stringByAppendingString:@".ShipIt"];
    NSArray *args = job[@"ProgramArguments"];
    if (![label isEqual:job[@"Label"]] || ![args isKindOfClass:NSArray.class] ||
        args.count < 2 || ![label isEqual:args[1]] ||
        ![args[0] isKindOfClass:NSString.class] ||
        ![args[0] hasSuffix:@"/Squirrel.framework/Resources/ShipIt"]) return job;

    // launchd otherwise throttles file preparation after our UI has quit.
    // Never change the installer, its arguments or its authorization policy.
    NSMutableDictionary *next = [job mutableCopy];
    next[@"ProcessType"] = @"Interactive";
    return next;
}

static BOOL configureInstaller(void) {
    Class launcher = NSClassFromString(@"SQRLShipItLauncher");
    Class signal = NSClassFromString(@"RACSignal");
    SEL request = NSSelectorFromString(@"shipItJobDictionary");
    Method method = class_getClassMethod(launcher, request);
    if (!matches(method, "@16@0:8") ||
        !matches(class_getInstanceMethod(signal, @selector(map:)), "@24@0:8@?16")) return NO;

    // Do not replace another framework's implementation, including other adapters.
    static dispatch_once_t once;
    static BOOL enabled;
    dispatch_once(&once, ^{
        Dl_info source;
        if (!dladdr((void *)method_getImplementation(method), &source) ||
            !source.dli_fname || !class_getImageName(launcher) ||
            strcmp(source.dli_fname, class_getImageName(launcher))) return;
        id (*original)(id, SEL) = (void *)method_getImplementation(method);
        IMP adjusted = imp_implementationWithBlock(^id(id receiver) {
            id result = original(receiver, request);
            @try {
                if (![result isKindOfClass:signal] ||
                    !matches(class_getInstanceMethod([result class], @selector(map:)),
                             "@24@0:8@?16")) return result;
                id mapped = [result map:^id(id job) {
                    @try { return scheduledJob(job); }
                    @catch (NSException *error) { return job; }
                }];
                return [mapped isKindOfClass:signal] ? mapped : result;
            } @catch (NSException *error) { return result; }
        });
        method_setImplementation(method, adjusted);
        enabled = YES;
    });
    return enabled;
}

// Node-API v1 module initializer. Return the supplied exports unchanged.
// No V8 ABI or dependency on a system Node installation.
void *napi_register_module_v1(void *env, void *exports) {
    if (!configureInstaller()) NSLog(@"Reflexio: using standard installer scheduling");
    return exports;
}
