#!/usr/bin/env bash
# Download the Ubuntu 24.04 cloud image
cd "$(dirname "$0")/../.."
curl -L -o vm/base.img https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img
