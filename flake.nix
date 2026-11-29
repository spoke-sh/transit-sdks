{
  description = "Transit SDK language toolchains and pinned runtime inputs";

  inputs.transit.url = "github:spoke-sh/transit/704fab230ba79726a2dfa2af9aee31fa42cbb0e9";
  inputs.nixpkgs.follows = "transit/nixpkgs";

  outputs =
    { transit, nixpkgs, ... }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
    in
    {
      devShells = nixpkgs.lib.genAttrs systems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          bindings = import ./nix/ci-bindings.nix {
            inherit pkgs;
            base = transit.devShells.${system}.ci-experience;
            sql-tools = transit.packages.${system}.sql-tools;
          };
        in
        {
          inherit bindings;
          default = bindings;
          ci-bindings = bindings;
        }
      );
      packages = nixpkgs.lib.genAttrs systems (system: {
        inherit (transit.packages.${system}) transit-serving-client transit-release;
      });
      formatter = nixpkgs.lib.genAttrs systems (system: nixpkgs.legacyPackages.${system}.nixfmt);
    };
}
