#!/bin/bash
#SBATCH -J audiveris-omr
#SBATCH -p 64c512g
#SBATCH -t 00:20:00
#SBATCH -c 4
#SBATCH --mem=8G
#SBATCH -o logs/audiveris_omr_%j.out
#SBATCH -e logs/audiveris_omr_%j.err

# V1.0 工作流 P(尽力项): Audiveris 真实 OMR 识别(上游示例 cucaracha.png)。
# 环境: JDK 25 = conda-forge openjdk(~/miniconda3/envs/jdk25);
#       jar   = gradle installDist 产物(经 VIOLINSENSE_AUDIVERIS_JAR 注入)。
# 退出码纪律: python rc 原样透传。
# Real OMR recognition of the upstream example score. Exit-code discipline.
# Usage: sbatch scripts/audiveris_recognize_test.sbatch
set -uo pipefail
cd "$SLURM_SUBMIT_DIR"
mkdir -p logs

export VIOLINSENSE_AUDIVERIS_JAVA=/dssg/home/acct-lyannan/cyrus.liu/miniconda3/envs/jdk25/bin/java
export VIOLINSENSE_AUDIVERIS_JAR=/dssg/home/acct-lyannan/cyrus.liu/violinsense/external/extracted/audiveris-master/audiveris-master/app/build/install/app/lib/audiveris.jar
export JAVA_HOME=/dssg/home/acct-lyannan/cyrus.liu/miniconda3/envs/jdk25

/dssg/home/acct-lyannan/cyrus.liu/venvs/vsai/bin/python scripts/audiveris_recognize_test.py
rc=$?
echo "AUDIVERIS_OMR_EXIT=$rc"
exit "$rc"
