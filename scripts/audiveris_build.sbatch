#!/bin/bash
#SBATCH -J audiveris-build
#SBATCH -p 64c512g
#SBATCH -t 00:50:00
#SBATCH -c 8
#SBATCH --mem=16G
#SBATCH -o logs/audiveris_build_%j.out
#SBATCH -e logs/audiveris_build_%j.err

# V1.0 工作流 P(尽力项): Audiveris OMR 引擎构建。
# JDK 25 = ~/miniconda3/envs/jdk25(conda-forge openjdk=25.0.5.1, 已实测 java -version);
# Gradle 9.4.1 发行包 = 本地 file:// (services.gradle.org 307 → github releases,
# github HTTPS 经集群代理 MITM — curl 不受信, 故走腾讯镜像落地本地 zip)。
# Maven Central / JBoss 直连可达(实测 200); 插件仓 plugins.gradle.org 未验证。
# 退出码纪律: gradle rc 原样透传。
# Best-effort Audiveris build: JDK25 from conda-forge, local gradle zip (github
# releases unreachable through MITM proxy), Maven Central reachable directly.
# Usage: sbatch scripts/audiveris_build.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

export JAVA_HOME=/dssg/home/acct-lyannan/cyrus.liu/miniconda3/envs/jdk25
export PATH="$JAVA_HOME/bin:$PATH"
# Gradle 不读 http_proxy 环境变量 — 经系统属性注入集群代理
# Gradle ignores http_proxy env vars — inject via JVM system properties.
export GRADLE_OPTS="-Dhttps.proxyHost=proxy2.pi.sjtu.edu.cn -Dhttps.proxyPort=3128 \
-Dhttp.proxyHost=proxy2.pi.sjtu.edu.cn -Dhttp.proxyPort=3128 \
-Dhttps.nonProxyHosts=localhost|127.0.0.1"

AUDDIR=/dssg/home/acct-lyannan/cyrus.liu/violinsense/external/extracted/audiveris-master/audiveris-master
cd "$AUDDIR"
# zip 提取无 git 元数据, gradle :app:getCommit 需要 — 幂等补一个 scratch 提交
# (zip extraction lacks git metadata; seed an idempotent scratch commit)
if [ ! -d .git ]; then
  git init -q
  git add -A
  git -c user.email=v1p0-workflow@local -c user.name=V1P0 \
      -c commit.gpgsign=false \
      commit -q -m "scratch: extracted from audiveris-master.zip (gradle getCommit needs a hash)"
  echo "git repo seeded"
fi
./gradlew --no-daemon :app:installDist
rc=$?
echo "AUDIVERIS_BUILD_EXIT=$rc"
exit "$rc"
