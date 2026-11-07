#!/bin/sh
# SeaweedFS (S3-compatible) with one key per service, scoped to one bucket (spec §10.3):
#   api    → Read + List  (it only signs download links)
#   worker → Read + Write + List
# No admin S3 identity exists. The bucket is created through `weed shell` inside this
# container, so no admin key is ever issued.
set -eu

: "${S3_BUCKET:?}" "${S3_API_ACCESS_KEY:?}" "${S3_API_SECRET_KEY:?}"
: "${S3_WORKER_ACCESS_KEY:?}" "${S3_WORKER_SECRET_KEY:?}"

umask 077
mkdir -p /etc/seaweedfs
cat > /etc/seaweedfs/s3.json <<EOF
{
  "identities": [
    {
      "name": "api",
      "credentials": [{ "accessKey": "${S3_API_ACCESS_KEY}", "secretKey": "${S3_API_SECRET_KEY}" }],
      "actions": ["Read:${S3_BUCKET}", "List:${S3_BUCKET}"]
    },
    {
      "name": "worker",
      "credentials": [{ "accessKey": "${S3_WORKER_ACCESS_KEY}", "secretKey": "${S3_WORKER_SECRET_KEY}" }],
      "actions": ["Read:${S3_BUCKET}", "Write:${S3_BUCKET}", "List:${S3_BUCKET}"]
    }
  ]
}
EOF

rm -f /tmp/ready
weed server -dir=/data -s3 -s3.port=8333 -s3.config=/etc/seaweedfs/s3.json \
  -master.volumeSizeLimitMB=1024 -volume.max=0 &
server_pid=$!

# Create the bucket once the cluster answers, then mark the container healthy.
until echo "s3.bucket.list" | weed shell -master=localhost:9333 >/dev/null 2>&1; do
  kill -0 "$server_pid" || exit 1
  sleep 1
done
if ! echo "s3.bucket.list" | weed shell -master=localhost:9333 2>/dev/null | grep -qw "$S3_BUCKET"; then
  echo "s3.bucket.create -name $S3_BUCKET" | weed shell -master=localhost:9333
fi
touch /tmp/ready

wait "$server_pid"
