# Review-only derivative of the #496 DB image. Supply only the three CPAN archives.
FROM 494915081306.dkr.ecr.ap-northeast-2.amazonaws.com/hobbytree/ai-item-catalog@sha256:791290531301a2d002ee2ce66842f2d526618bf11bf463a337e9f5f049a76fae
RUN --network=none --mount=type=bind,source=.,target=/modules,readonly <<'SH'
set -eu
cd /modules
sha256sum -c - <<'HASHES'
34163bc1bf6e4d33e2157e73eca501fd2dcb34b1f4d6544a66f8af5f1ef016de  File-Path-2.23.tar.gz
07aa8d6b8ceeac098e82f6537646e2a39c4cfce051ae43b4c0e9ca5d598a2d45  Module-Load-0.40.tar.gz
cac9135ad9b99d1ab2fc1fa850e6bb226346352c2540c4be7bc0a50f96204218  CPAN-Meta-YAML-0.022.tar.gz
HASHES
test "$(perl -MConfig -e 'print $Config{installsitelib}')" = /usr/local/share/perl/5.40.1
test "$(apt-get -s purge less | awk '/^Purg / {print $2}')" = less
DEBIAN_FRONTEND=noninteractive apt-get -y --no-download purge less
# Keep the package and record the disabled mode in dpkg.
test -f /usr/bin/login
dpkg-statoverride --update --add root root 0000 /usr/bin/login
test "$(stat -c '%a' /usr/bin/login)" = 0
test ! -x /usr/bin/login
install_module() {
  path="/usr/local/share/perl/5.40.1/$2"
  mkdir -p "$(dirname "$path")"
  tar -xOzf "$1.tar.gz" "$1/lib/$2" > "$path"
  test -s "$path"
  chmod 0644 "$path"
}
install_module File-Path-2.23 File/Path.pm
install_module Module-Load-0.40 Module/Load.pm
install_module CPAN-Meta-YAML-0.022 CPAN/Meta/YAML.pm
mkdir -p /usr/local/share/doc/CPAN-Meta-YAML
tar -xOzf CPAN-Meta-YAML-0.022.tar.gz CPAN-Meta-YAML-0.022/LICENSE > /usr/local/share/doc/CPAN-Meta-YAML/LICENSE
# Only install the reviewed pure Perl files. Do not execute build scripts.
perl -T -MFile::Path=2.23 -MModule::Load=0.40 -MCPAN::Meta::YAML=0.022 -e 1
test -z "$(dpkg --audit)"
apt-get check
for exe in mount umount nsenter unshare less; do
  if command -v "$exe"; then exit 1; fi
done
SH
