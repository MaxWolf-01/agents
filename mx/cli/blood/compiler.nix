# The Blood compiler, a binary release.
# A new release can compile a program into one that gives a wrong result without an error, so it moves only with a pass of mx/cli/blood.full.ts, and the bugs listed in mx/skills/cli/BLOOD.md are tried again.
{ stdenv, fetchurl, autoPatchelfHook, makeWrapper, clang }:
stdenv.mkDerivation (finalAttrs: {
  pname = "blood";
  version = "0.0.25";
  src = fetchurl {
    url = "https://github.com/anomalyco/blood/releases/download/v${finalAttrs.version}/blood-${finalAttrs.version}-linux-x86_64.tar.gz";
    hash = "sha256-DF6Qh37aKhdFANvgLzezWwxedxp+YJGbPrQstRf9foQ=";
  };
  sourceRoot = ".";
  nativeBuildInputs = [ autoPatchelfHook makeWrapper ];
  # Left to itself Blood takes the clang behind Nix's wrapper, which finds no C library.
  installPhase = ''
    mkdir -p $out/lib/blood $out/bin
    cp -r blood share std-store $out/lib/blood/
    makeWrapper $out/lib/blood/blood $out/bin/blood --set-default BLOOD_CC ${clang}/bin/clang
  '';
})
