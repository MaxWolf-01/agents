# The library, checked and tested, and the programs mx/cli/blood.full.ts compares with cli.ts.
{ pkgs ? import (fetchTarball {
    url = "https://github.com/NixOS/nixpkgs/archive/23bf3288d87fd6d46b0f2ef6e7050b770839f5d6.tar.gz";
    sha256 = "sha256-NxW4dvb9hbBje56jymYsBWiG0ychvcbDJknuLDnO7zE=";
  }) { } }:
pkgs.stdenvNoCC.mkDerivation {
  name = "cli-in-blood";
  src = pkgs.lib.fileset.toSource {
    root = ./.;
    fileset = pkgs.lib.fileset.unions [ ./workspace.blood ./tool (pkgs.lib.fileset.fileFilter (f: f.hasExt "blood") ./compare) ];
  };
  nativeBuildInputs = [ (pkgs.callPackage ./compiler.nix { }) ];
  buildPhase = ''
    export HOME=$TMPDIR
    blood check
    blood build compare.main -o answers
    blood build compare.tracker.main -o tracker
    blood build compare.gitlet.main -o gitlet
  '';
  doCheck = true;
  checkPhase = "blood test";
  installPhase = "install -D -t $out/bin answers tracker gitlet";
}
