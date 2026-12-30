# Suspends a throwaway NixOS VM through a job's end, a wait's deadline and a call's window: each is told at the
# resume. suspend.test runs its driver, with the path of the job script under test in $JOB.
# Were that script named in here, every change to it would need a new driver built.
#
# The nixpkgs is that of this host's flake registry.
let
  pkgs = (builtins.getFlake "nixpkgs").legacyPackages.x86_64-linux;
  script = pkgs.writeText "suspends" ''
    timed() { local name=$1; shift; "$@" > /root/$name.out 2>&1; echo "$name exit=$? $EPOCHSECONDS" >> /root/ended; }
    began=$EPOCHSECONDS
    job run long -- sleep 600
    job run ends -- bash -c "until (( EPOCHSECONDS >= $began + 60 )); do sleep 0.1; done; exit 3"
    timed deadline job wait long --deadline 60 &
    timed end job wait ends --deadline 600 &
    timed window job call window --within 60 -- sleep 600 &
    # Asleep before one has its deadline, the VM would have it begin its 60 s at the resume.
    until (( $(pgrep -fc '^perl - caller [0-9]+ job [^ ]*/(long|ends|window) .*ends [0-9]+') == 3 )); do sleep 0.1; done
    echo mem > /sys/power/state
    resumed=$EPOCHSECONDS
    wait
    {
        while read -r name exit at; do
            # A clock that stood still through the suspend would have most of its 60 s to go.
            (( at >= resumed && at <= resumed + 20 )) && at="in time" || at="$((at - resumed)) s after the resume"
            echo "$name $exit $at"
        done < <(sort /root/ended)
    } > /root/said.new
    mv /root/said.new /root/said
  '';
  # Reading a tar, mkfs.erofs first stretches the image to a sparse 2 TiB, whatever the store's size.
  # Under a file-size limit SIGXFSZ kills it there; with the signal ignored it spools to a temporary file instead.
  # That file, a little larger than the image, is then the one that has to fit the limit.
  # The test driver's Python resets the signal in what it starts, so it is ignored here.
  erofs-utils = pkgs.writeShellScriptBin "mkfs.erofs" ''
    trap "" XFSZ
    exec ${pkgs.erofs-utils}/bin/mkfs.erofs "$@"
  '';
in
pkgs.testers.runNixOSTest {
  name = "job-suspend";
  nodes.machine = { lib, pkgs, ... }: {
    # virtiofs, which the VM would share the host's store over, refuses a suspend.
    virtualisation.useNixStoreImage = true;
    virtualisation.sharedDirectories = lib.mkForce { };
    virtualisation.host.pkgs = lib.mkForce (pkgs // { inherit erofs-utils; });
    # On the clock source a test VM picks, acpi_pm, no timer fires after the wake.
    boot.kernelParams = lib.mkAfter [ "clocksource=kvm-clock" ];
    environment.systemPackages = with pkgs; [ tmux perl procps util-linux ];
  };
  testScript = ''
    import base64
    import os
    import time

    machine.wait_for_unit("multi-user.target")
    with open(os.environ["JOB"], "rb") as job:
        text = base64.b64encode(job.read()).decode()
    # Each part a command of its own: Linux takes 128 KiB in one argument, which copy_from_host_via_shell puts a whole file in.
    machine.succeed("mkdir -p /root/bin", *(f"echo {text[at:at + 96_000]} | base64 -d >> /root/bin/job" for at in range(0, len(text), 96_000)))
    machine.succeed("chmod +x /root/bin/job")
    machine.succeed("systemd-run --unit=suspends --setenv=HOME=/root --setenv=PATH=/root/bin:$PATH bash ${script}")
    while "suspended" not in machine.send_monitor_command("info status"):
        time.sleep(0.1)
    # Longer than the deadline and the window have left.
    time.sleep(65)
    machine.send_monitor_command("system_wakeup")
    machine.wait_for_file("/root/said", timeout=240)
    said = machine.succeed("cat /root/said")
    print(said)
    for line in ("deadline exit=5 in time", "end exit=1 in time", "window exit=0 in time"):
        assert line in said, f"no '{line}'"
  '';
}
