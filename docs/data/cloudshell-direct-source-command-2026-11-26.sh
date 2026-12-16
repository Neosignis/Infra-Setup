aws s3api get-object --region us-east-1 --bucket neosignis-datasets-324793866495-us-east-1 --expected-bucket-owner 324793866495 --key operations/source-direct-2026-11-26/start-e64a4f6cb0eaa1f7e4dcafb35d3bb0580d2cf812d6e911128d233ccf13380faf.sh --version-id gkLQiGNsvG6fb1G_5xMEx8STNWloKSex /tmp/neosignis-source-start.sh >/dev/null &&
printf '%s\n' 'e64a4f6cb0eaa1f7e4dcafb35d3bb0580d2cf812d6e911128d233ccf13380faf  /tmp/neosignis-source-start.sh' | sha256sum -c &&
bash /tmp/neosignis-source-start.sh
