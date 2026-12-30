{
  description = "The tools this repo's checks start, pinned; what uv and npm fetch is pinned by the Makefile and the lockfiles";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";

  outputs = { nixpkgs, ... }: {
    devShells = nixpkgs.lib.genAttrs [ "x86_64-linux" "aarch64-linux" ] (system: {
      default = with nixpkgs.legacyPackages.${system}; mkShellNoCC {
        packages = [
          bubblewrap chromium curl dbus fd file firefox git glib inotify-tools iproute2 jq less libnotify nodejs openssh perl procps
          python3 ripgrep rsync sops systemd tmux util-linux uv which xdg-dbus-proxy zsh
        ];
        # A Python of nixpkgs finds none of the libraries that the wheels uv installs are linked against.
        UV_PYTHON_PREFERENCE = "only-managed";
        TZDIR = "${tzdata}/share/zoneinfo";
      };
    });
  };
}
