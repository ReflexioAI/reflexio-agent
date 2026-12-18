// Inspect Squirrel's launch request without submitting anything to launchd.
#import <Foundation/Foundation.h>
#import <dlfcn.h>

@interface NSObject (InstallerProbe)
+ (id)shipItJobDictionary;
- (id)subscribeNext:(void (^)(id))block error:(void (^)(NSError *))error;
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) return 1;
        void *library = dlopen(argv[2], RTLD_NOW | RTLD_LOCAL);
        if (!library) return 4;
        void *(*load)(void *, void *) = dlsym(library, "napi_register_module_v1");
        id (*schedule)(id) = dlsym(library, "scheduledJob");
        if (!load || !schedule) return 5;
        // Unsupported or malformed requests must be returned as-is.
        for (id job in @[@"unexpected", @{}, @{@"ProgramArguments": @[]},
                         @{@"ProcessType": @"Standard"}]) {
            if (schedule(job) != job) return 8;
        }
        NSString *folder = [NSString stringWithUTF8String:argv[1]];
        for (NSString *name in @[@"Mantle", @"ReactiveObjC", @"Squirrel"]) {
            NSString *path = [folder stringByAppendingFormat:@"/%@.framework/%@", name, name];
            if (!dlopen(path.fileSystemRepresentation, RTLD_NOW | RTLD_GLOBAL)) return 2;
        }
        Class launcher = NSClassFromString(@"SQRLShipItLauncher");
        if (![launcher respondsToSelector:@selector(shipItJobDictionary)]) return 3;
        [[launcher shipItJobDictionary] subscribeNext:^(NSDictionary *initial) {
            if (initial[@"ProcessType"]) exit(4);
            for (NSDictionary *diff in @[@{@"Label": @"Another.ShipIt"},
                                         @{@"ProcessType": @"Standard"},
                                         @{@"ProgramArguments": @[@"/bin/other", initial[@"Label"]]}]) {
                NSMutableDictionary *job = [initial mutableCopy];
                [job addEntriesFromDictionary:diff];
                if (schedule(job) != job) exit(9);
            }
            load(NULL, NULL);
            load(NULL, NULL);
            NSMutableDictionary *expected = [initial mutableCopy];
            expected[@"ProcessType"] = @"Interactive";
            [[launcher shipItJobDictionary] subscribeNext:^(NSDictionary *actual) {
                exit([expected isEqual:actual] ? 0 : 6);
            } error:^(NSError *error) { NSLog(@"%@", error); exit(10); }];
        } error:^(NSError *error) { NSLog(@"%@", error); exit(11); }];
        [[NSRunLoop currentRunLoop] run];
    }
    return 7;
}
