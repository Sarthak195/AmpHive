#!/usr/bin/env bash
# =============================================================================
# Create the Oracle Object Storage side of the nightly backup. Run once by the
# owner, in Git Bash on the laptop that has the Oracle CLI:
#   bash deploy/scripts/setup_backup_bucket.sh
# Safe to run again. It makes sure that:
#   - the private bucket amphive-db-backups exists (Mumbai),
#   - objects are deleted after 30 days, with the IAM policy Oracle requires
#     before its Object Storage service may delete anything,
#   - one write-only upload link exists (it cannot read, list or delete).
# The link is printed once, as the BACKUP_UPLOAD_URL line for ops.env on the
# server. Treat it like a password: whoever has it can fill the bucket.
#
# Stays inside Always Free (20 GB of object storage, 50,000 requests a month):
# one night is about 11 MB and 3 requests, plus the charger photos.
#
# Env overrides: OCI (path of the CLI), LINK_DAYS (default 365), COMPARTMENT
# (default: the tenancy), TENANCY (default: from ~/.oci/config).
# =============================================================================
set -euo pipefail

BUCKET=amphive-db-backups
REGION=ap-mumbai-1   # the tenancy's home region, which IAM changes need
LINK_NAME=amphive-backup-upload
POLICY_NAME=amphive-backup-lifecycle
LINK_DAYS="${LINK_DAYS:-365}"
RULES='[{"name":"delete-after-30-days","action":"DELETE","target":"objects","timeAmount":30,"timeUnit":"DAYS","isEnabled":true},
{"name":"abort-unfinished-uploads","action":"ABORT","target":"multipart-uploads","timeAmount":7,"timeUnit":"DAYS","isEnabled":true}]'

die() { echo "setup_backup_bucket.sh: ERROR: $*" >&2; exit 1; }

OCI="${OCI:-$HOME/.oci-cli-venv/Scripts/oci.exe}"
command -v "$OCI" >/dev/null || die "Oracle CLI not found at $OCI (set OCI=/path/to/oci)"
CONFIG="${OCI_CLI_CONFIG_FILE:-$HOME/.oci/config}"
TENANCY="${TENANCY:-$(sed -n 's/^tenancy[[:space:]]*=[[:space:]]*//p' "$CONFIG" | head -n 1 | tr -d '\r')}"
[ -n "$TENANCY" ] || die "no tenancy= line in $CONFIG"
COMPARTMENT="${COMPARTMENT:-$TENANCY}"

# The CLI is a Windows program: strip the CR from what it prints.
oci_() { "$OCI" --region "$REGION" "$@" | tr -d '\r'; }

# 1) Private bucket.
if access=$(oci_ os bucket get --bucket-name "$BUCKET" --query 'data."public-access-type"' --raw-output 2>/dev/null); then
    [ "$access" = NoPublicAccess ] \
        || die "bucket $BUCKET exists but its public access is '$access'. Make it private in the console, then run this again."
    echo "Bucket $BUCKET: exists and is private."
else
    oci_ os bucket create --compartment-id "$COMPARTMENT" --name "$BUCKET" --public-access-type NoPublicAccess >/dev/null
    echo "Bucket $BUCKET: created, private, in $REGION."
fi

# 2) IAM policy for the Object Storage service, then the 30-day rule.
if [ "$COMPARTMENT" = "$TENANCY" ]; then SCOPE="tenancy"; else SCOPE="compartment id $COMPARTMENT"; fi
STATEMENT="Allow service objectstorage-$REGION to manage object-family in $SCOPE where any {request.permission='BUCKET_INSPECT', request.permission='BUCKET_READ', request.permission='OBJECT_INSPECT', request.permission='OBJECT_UPDATE_TIER', request.permission='OBJECT_DELETE', request.permission='OBJECT_VERSION_DELETE'}"
have=$(oci_ iam policy list --compartment-id "$TENANCY" --name "$POLICY_NAME" --query 'data[0].name' --raw-output)
if [ "$have" = "$POLICY_NAME" ]; then
    echo "IAM policy $POLICY_NAME: exists."
else
    oci_ iam policy create --compartment-id "$TENANCY" --name "$POLICY_NAME" \
        --description "Lets Object Storage delete old AmpHive backups" \
        --statements "[\"$STATEMENT\"]" >/dev/null
    echo "IAM policy $POLICY_NAME: created."
fi
# A new policy takes a moment to apply, so the rule is tried a few times.
# put replaces every rule on the bucket, so running again changes nothing.
for attempt in 1 2 3 4 5 6; do
    oci_ os object-lifecycle-policy put --bucket-name "$BUCKET" --items "$RULES" --force >/dev/null && break
    [ "$attempt" -lt 6 ] || die "could not set the 30-day rule. Wait a few minutes and run this again."
    echo "Waiting for the IAM policy to apply (attempt $attempt of 6)..."
    sleep 30
done
echo "Lifecycle: objects are deleted after 30 days."

# 3) One write-only upload link.
# newest_link FIELD: that field of the link with our name that expires last.
newest_link() {
    oci_ os preauth-request list --bucket-name "$BUCKET" --all \
        --query "sort_by(data[?name=='$LINK_NAME'], &\"time-expires\")[-1].$1" --raw-output
}
expires=$(newest_link '"time-expires"')
if [ -n "$expires" ] && [ "$(date -u -d "$expires" +%s)" -gt "$(date -u -d '+30 days' +%s)" ]; then
    id=$(newest_link id)
    echo "Upload link $LINK_NAME: exists, expires $expires."
    echo "Oracle shows a link's address only when it is created, so it cannot be printed again."
    echo "If ops.env on the server does not have it, delete this link and run this script again:"
    echo "  \"$OCI\" --region $REGION os preauth-request delete --bucket-name $BUCKET --par-id '$id'"
    exit 0
fi
new_expiry=$(date -u -d "+$LINK_DAYS days" +%Y-%m-%dT%H:%M:%SZ)
uri=$(oci_ os preauth-request create --bucket-name "$BUCKET" --name "$LINK_NAME" \
          --access-type AnyObjectWrite --time-expires "$new_expiry" \
          --query 'data."access-uri"' --raw-output)
case $uri in
    /p/*/o/) ;;
    *) die "Oracle did not return an upload link (got: '$uri')" ;;
esac
[ -z "$expires" ] || echo "The older link expires $expires; it keeps working until then."
echo "Upload link $LINK_NAME: created, expires $new_expiry."
echo "Run this script again before that date for a new one. This line is shown only now;"
echo "put it in ops.env on the server:"
echo
echo "BACKUP_UPLOAD_URL=https://objectstorage.$REGION.oraclecloud.com$uri"
