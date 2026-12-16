#!/bin/bash
#SBATCH -J npmtest
#SBATCH -p 64c512g
#SBATCH -t 00:10:00
#SBATCH -c 2
#SBATCH --mem=4G
#SBATCH -o logs/npmtest_%j.out
#SBATCH -e logs/npmtest_%j.err
# 前端统一 npm test 验证入口。
# 修正(PI R5 Task 0): 旧版 `npm test | tail` 后 echo 吞掉退出码 → 作业恒
# COMPLETED 掩盖失败。现在显式传递真实退出码: 管道在 pipefail 下保留
# npm test 的失败码, 脚本以同一码退出, sacct 可直接判 PASS/FAILED。
# Frontend unified npm-test verify entry. Fix (PI R5 Task 0): the old
# `npm test | tail; echo` swallowed the exit code so the job always ended
# COMPLETED. Now the real npm-test exit code is propagated as the job's
# exit status so sacct reflects PASS/FAILED honestly.
set -uo pipefail
cd "$SLURM_SUBMIT_DIR/web"
"$HOME/.local/node/bin/npm" test 2>&1 | tail -12
rc=${PIPESTATUS[0]}
echo "NPMTEST_DONE rc=$rc"
exit "$rc"
