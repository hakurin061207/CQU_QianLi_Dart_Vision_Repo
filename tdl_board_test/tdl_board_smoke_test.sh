#!/bin/sh

# Run this script on the CV181X development board, not on the x86 host.
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SDK_ROOT=${SDK_ROOT:-$(CDPATH= cd -- "$SCRIPT_DIR/../sdk_package" && pwd)}
INSTALL_DIR=${TDL_INSTALL_DIR:-"$SDK_ROOT/sophpi/tdl_sdk/install/CV181X.release"}
OUTPUT_DIR=${OUTPUT_DIR:-"$SCRIPT_DIR/output"}
HAND_IMAGE=${1:-${HAND_IMAGE:-}}

FACE_MODEL="$SDK_ROOT/sophpi/cvi_rtsp/cvi_models/scrfd_det_face_432_768_INT8_cv181x.cvimodel"
FACE_IMAGE="$SDK_ROOT/sophpi/install/soc_sg2002_wevb_riscv64_sd/tpu_musl_riscv64/cvitek_tpu_sdk/samples/samples_extra/data/obama1.jpg"
POSE_MODEL="$SDK_ROOT/sophpi/ipcamera/resource/ai_models/181x/keypoint_yolov8pose_person17_384_640_INT8_cv181x.cvimodel"
POSE_IMAGE="$SDK_ROOT/sophpi/install/soc_sg2002_wevb_riscv64_sd/tpu_musl_riscv64/cvitek_tpu_sdk/samples/samples_extra/data/pose_demo_2.jpg"
HAND_DET_MODEL="$SDK_ROOT/tdl_models/cv181x/yolov8n_det_hand_384_640_INT8_cv181x.cvimodel"
HAND_KP_MODEL="$SDK_ROOT/tdl_models/cv181x/keypoint_hand_128_128_INT8_cv181x.cvimodel"
HAND_CLS_MODEL="$SDK_ROOT/tdl_models/cv181x/cls_keypoint_hand_gesture_1_42_INT8_cv181x.cvimodel"

fail() {
  printf 'ERROR: %s\n' "$1" >&2
  exit 1
}

check_file() {
  [ -f "$1" ] || fail "missing file: $1"
}

[ "$(uname -m)" = "riscv64" ] ||
  fail "this executable test must run on the RISC-V development board"

check_file "$INSTALL_DIR/bin/c/sample_face_detection"
check_file "$INSTALL_DIR/bin/c/sample_pose"
check_file "$FACE_MODEL"
check_file "$FACE_IMAGE"
check_file "$POSE_MODEL"
check_file "$POSE_IMAGE"

mkdir -p "$OUTPUT_DIR"

# The sample binaries contain host-side rpaths, so load the board-side libraries
# from the NFS installation before running them.
cd "$INSTALL_DIR"
set +u
. ./scripts/sample_envsetup.sh
set -u

printf '\n[1/3] Face detection smoke test\n'
./bin/c/sample_face_detection \
  -m "$FACE_MODEL" \
  -i "$FACE_IMAGE" \
  -o "$OUTPUT_DIR/face_detection.jpg"

printf '\n[2/3] YOLOv8 human-keypoint smoke test\n'
./bin/c/sample_pose \
  -m "$POSE_MODEL" \
  -i "$POSE_IMAGE" \
  -o "$OUTPUT_DIR/pose_keypoints.jpg"

printf '\n[3/3] Hand detection, keypoints and gesture\n'
if [ -n "$HAND_IMAGE" ]; then
  check_file "$HAND_IMAGE"
  check_file "$HAND_DET_MODEL"
  check_file "$HAND_KP_MODEL"
  check_file "$HAND_CLS_MODEL"

  mkdir -p "$OUTPUT_DIR/cpp_hand"
  (
    cd "$OUTPUT_DIR/cpp_hand"
    "$INSTALL_DIR/bin/cpp/sample_img_hand_keypoint_gesture" \
      "$SDK_ROOT/tdl_models" \
      "$HAND_IMAGE"
  )

  # sample_keypoints takes an already cropped image and one keypoint model.
  ./bin/c/sample_keypoints \
    -m "$HAND_KP_MODEL" \
    -i "$OUTPUT_DIR/cpp_hand/hand_crop_0.jpg" \
    -o "$OUTPUT_DIR/hand_keypoints_c.jpg"
else
  printf 'SKIPPED: pass a hand image as the first argument or set HAND_IMAGE.\n'
fi

printf '\nGenerated images:\n'
ls -l "$OUTPUT_DIR/face_detection.jpg" "$OUTPUT_DIR/pose_keypoints.jpg"
if [ -n "$HAND_IMAGE" ]; then
  ls -l "$OUTPUT_DIR/cpp_hand/"* "$OUTPUT_DIR/hand_keypoints_c.jpg"
fi
