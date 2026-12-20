ssh root@10.73.34.1

INSTALL=/mnt/nfs_hakurin_ubuntu/sophpi/tdl_sdk/install/CV181X.release
cd "$INSTALL"
set +u
. ./scripts/sample_envsetup.sh
set -u

mkdir -p /tmp/hand_cpp
cd /tmp/hand_cpp

"$INSTALL/bin/cpp/sample_img_hand_keypoint_gesture" \
  /mnt/nfs_hakurin_ubuntu/tdl_models \
  /root/tdl_board_test/input/hand_input.jpg
