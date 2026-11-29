const std = @import("std");
pub fn build(b: *std.Build) void {
    const target = b.standardTargetOptions(.{});
    const optimize = b.standardOptimizeOption(.{});
    const settings = .{ .target = target, .optimize = optimize };
    const client = b.dependency("transit_sdk_client", settings);
    const module = b.addModule("transit_sdk_station", .{ .target = target, .optimize = optimize, .link_libc = true, .link_libcpp = true });
    module.addIncludePath(b.path("include"));
    module.addIncludePath(client.path("include"));
    module.addIncludePath(b.dependency("transit_client", settings).path("include"));
    module.addIncludePath(b.dependency("transit_station_bindings", settings).path("include"));
    module.linkLibrary(client.artifact("transit_sdk_client"));
    module.addRPathSpecial("$ORIGIN");
    for ([_][]const u8{ "src/bridge.cpp", "src/behavior.cpp", "src/capture.cpp", "src/document_change.cpp", "src/http.cpp", "src/grpc.cpp", "src/unified.cpp", "src/retained.cpp", "src/catalog.cpp", "src/catalog_values.cpp", "src/catalog_decode.cpp", "src/logical.cpp" }) |source| {
        module.addCSourceFile(.{ .file = b.path(source), .flags = &.{ "-std=c++17", "-Wall", "-Wextra", "-Werror" } });
    }
    module.linkSystemLibrary("dl", .{});
    module.linkSystemLibrary("pthread", .{});
    const library = b.addLibrary(.{ .name = "transit_sdk_station", .linkage = .dynamic, .root_module = module });
    library.installHeadersDirectory(b.path("include"), "", .{});
    b.installArtifact(library);
    const check = b.step("check", "Compile and verify the typed Station C SDK");
    const c11 = b.createModule(.{ .target = target, .optimize = optimize, .link_libc = true });
    c11.addIncludePath(b.path("include"));
    c11.addIncludePath(client.path("include"));
    c11.addCSourceFile(.{ .file = b.path("tests/behavior_c11.c"), .flags = &.{ "-std=c11", "-Wall", "-Wextra", "-Werror" } });
    c11.linkLibrary(library);
    const caller = b.addExecutable(.{ .name = "transit-c-station-check", .root_module = c11 });
    check.dependOn(&b.addRunArtifact(caller).step);
}
