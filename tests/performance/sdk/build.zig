const std = @import("std");

pub fn build(b: *std.Build) void {
    const target = b.standardTargetOptions(.{});
    const optimize = b.standardOptimizeOption(.{});
    const sdk = b.dependency("sdk", .{ .target = target, .optimize = optimize });
    const module = b.createModule(.{
        .root_source_file = b.path("performance.zig"),
        .target = target,
        .optimize = optimize,
        .link_libc = true,
    });
    inline for (.{ "transit_data_client", "transit_catalog", "transit_query_direct" }) |name| {
        module.addImport(name, sdk.module(name));
    }
    b.installArtifact(b.addExecutable(.{ .name = "transit-sdk-performance", .root_module = module }));
}
