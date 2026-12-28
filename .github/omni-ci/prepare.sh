#!/bin/bash
# One ephemeral GitHub-hosted x86 runner. Never run on a self-hosted machine.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${CI_HOST_KIND:-}" = github-hosted
test "${GITHUB_REPOSITORY:-}" = menik1126/adapters
test -c /dev/kvm
sudo python3 -c 'import fcntl,os; print("KVM API",fcntl.ioctl(os.open("/dev/kvm",os.O_RDWR),0xae00))'
df -h . /mnt
free -h
docker version
adapter=$PWD/src/os-omni
work="$RUNNER_TEMP/omni"
mkdir -m 700 "$work"
cd "$work"
# The VMware chain and converted disk temporarily coexist. Release the
# disposable runner's unused mobile, Haskell and .NET SDKs first.
sudo rm -rf -- /usr/local/lib/android /usr/local/.ghcup /opt/ghc /usr/share/dotnet
df -h .
sudo apt-get update -q
sudo apt-get install -y --no-install-recommends zstd qemu-utils libguestfs-tools \
  guestfs-tools python3-venv linux-image-virtual
python3 -m venv tools
tools/bin/pip install --disable-pip-version-check -q 'uv==0.13.12'
export PATH="$work/tools/bin:$PATH"
echo "$work/tools/bin" >> "$GITHUB_PATH"
uv pip install --python tools/bin/python "harbor==$HARBOR_VERSION"
harbor --version
revision=7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1
git init -q upstream
git -C upstream fetch --depth=1 https://github.com/OS-Copilot/OS-Omni.git "$revision"
git -C upstream show "$revision":platforms/linux/guest/runtime_server.py > runtime_server.py
echo 'ff3d3529127520210910f9d9f115b8d5cc2e6b49855a39f38155e9be00df0d2f  runtime_server.py' | sha256sum -c -
archive=os-omni-linux-ubuntu-x86-vm-20260831-v3.tar.zst
url=https://huggingface.co/datasets/Cloudriver/OS-Omni-VM/resolve/b9a9f4d94abee86360067d3da7d288c821d10241/linux/v3/$archive
df -h .
curl --fail --silent --show-error --location --retry 3 --max-time 1800 -o "$archive" "$url"
echo "8444f2e7396c3a0d64e989e4ee81906a3cf548b0ec3facdac364a012474381be  $archive" | sha256sum -c -
tar --zstd --no-same-owner -xf "$archive"
rm -- "$archive"
child=Ubuntu-x86/Ubuntu-cl3-compact-000001.vmdk
qemu-img info -f vmdk --backing-chain "$child"
df -h .
mkdir prepared
disk="$work/prepared/linux.qcow2"
qemu-img convert -f vmdk -O qcow2 "$child" "$disk"
qemu-img info --backing-chain "$disk"
rm -rf -- "$work/Ubuntu-x86"
cat > provision.sh <<'GUEST'
#!/bin/sh
set -eu
gdm=/etc/gdm3/custom.conf
grep -qx '\[daemon\]' "$gdm"
sed -i -E '/^[[:space:]]*(WaylandEnable|AutomaticLoginEnable|AutomaticLogin)[[:space:]]*=/d' "$gdm"
sed -i '/^\[daemon\]$/a WaylandEnable=false\nAutomaticLoginEnable=true\nAutomaticLogin=user' "$gdm"
chmod 0644 /var/tmp/prepare-guest.sh /var/tmp/runtime_server.py
runuser -u user -- env HOME=/home/user XDG_CONFIG_HOME=/home/user/.config \
  PIP_NO_INDEX=1 bash /var/tmp/prepare-guest.sh /var/tmp/runtime_server.py
test -x /home/user/os-omni-runtime/start.sh
test -s /home/user/.config/autostart/os-omni-runtime.desktop
if test -e /home/user/.cache/helloworld_deltachat/seed_v2.tar.gz; then
    echo 'cached' > /var/tmp/omni-seed-state
else
    echo 'uncached' > /var/tmp/omni-seed-state
fi
GUEST
sudo env LIBGUESTFS_BACKEND=direct virt-customize --no-network --format qcow2 -a "$disk" \
  --upload "$adapter/src/os_omni/guest/prepare-guest.sh:/var/tmp/prepare-guest.sh" \
  --upload "$work/runtime_server.py:/var/tmp/runtime_server.py" \
  --run "$work/provision.sh"
sudo env LIBGUESTFS_BACKEND=direct virt-cat --format qcow2 -a "$disk" /var/tmp/omni-seed-state
sudo chown "$(id -u):$(id -g)" "$disk"
qemu-img check -f qcow2 "$disk"
chmod 0444 "$disk"
(cd prepared && sha256sum linux.qcow2) | tee linux.qcow2.sha256
df -h .
