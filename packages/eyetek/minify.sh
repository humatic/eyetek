#!/bin/bash

# pyminify \
#     --in-place \
#     --remove-literal-statements \
#     --rename-globals \
#     --preserve-globals "Finetuner,InferenceThread,save_recording" \
#     src/eyetek/model.py

pyminify \
    --in-place \
    --remove-literal-statements \
    src/eyetek-server/apps/ \
    src/eyetek-server/model/ \
    src/eyetek-server/gui.py \
    src/eyetek-server/utils.py \
