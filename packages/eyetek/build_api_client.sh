#!/bin/bash

set -e

# Change directory to this folder, even if script symlinked
cd $(dirname "$(realpath "$0")")

BUILD_DIR="build_client"
mkdir -p $BUILD_DIR

# Generate OpenAPI spec
YAML_PATH="${BUILD_DIR}/openapi.yaml"
python -c "from eyetek.server.api import get_openapi_yaml; print(get_openapi_yaml())" > $YAML_PATH

# Generate Python client in build folder
TEMP_NAME="__openapi_tmp_123abc__"
openapi-generator-cli generate -g python -i $YAML_PATH -o $BUILD_DIR --additional-properties=packageName="$TEMP_NAME"

# Scan through all package files and make imports relative. For example:
#   import openapi_client.models  ==> from . import models
#   from openapi_client import rest  ==>  from . import rest
#   from openapi_client.configuration import Configuration  ==>  from .configuration import Configuration
PKG_DIR="${BUILD_DIR}/${TEMP_NAME}"

find "${PKG_DIR}/api" "${PKG_DIR}/models" -type f -name "*.py" -exec sed -i \
  -e "s/from ${TEMP_NAME}\(\.[a-zA-Z0-9_\.]*\) import /from .\1 import /g" \
  {} +
find "$PKG_DIR" -type f -name "*.py" -exec sed -i \
  -e "s/from ${TEMP_NAME} import /from . import /g" \
  -e "s/from ${TEMP_NAME}\.\([a-zA-Z0-9_\.]*\) import /from .\1 import /g" \
  -e "s/import ${TEMP_NAME}\.\([a-zA-Z0-9_\.]*\)/from . import \1/g" \
  -e "s/\b${TEMP_NAME}\.models\b/models/g" \
  -e "s/logging.getLogger(\"${TEMP_NAME}\")/logging.getLogger(__name__)/g" \
  {} +

# Sanity check: find any missing references
grep -R "${TEMP_NAME}" "$PKG_DIR" || true

# Copy client code into main package (overwrite old files)
TARG_DIR="src/eyetek/server/api/client/_openapi_client"
rm -rf $TARG_DIR
cp -r $PKG_DIR $TARG_DIR
