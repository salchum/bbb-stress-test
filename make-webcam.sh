#!/bin/sh
# Webcam-like video for the bots: a moving head, a textured shirt and sensor
# noise, 640x480 at 30 fps, in a seamless 4-second loop. ffmpeg is in the image:
#
#   docker run --rm -i --entrypoint sh bbb-stress-test:latest < make-webcam.sh > webcam-640.y4m
#
# Then set WEBCAM_FILE=./webcam-640.y4m in .env.
HEAD='lte(hypot((X-320-60*sin(PI*T/2))/110\,(Y-210-12*sin(PI*T))/145)\,1)'
HEAD_CHROMA='lte(hypot((X-160-30*sin(PI*T/2))/55\,(Y-105-6*sin(PI*T))/72.5)\,1)'
SHIRT='gt(Y\,350)*lt(abs(X-320-40*sin(PI*T/2))\,210)'
LUM="if($HEAD\,165+25*sin(X/9)*sin(Y/13+PI*T)\,if($SHIRT\,70+12*sin(X/5)\,110+40*sin(X/60)*cos(Y/45)))"

exec ffmpeg -nostdin -v error \
  -f lavfi -i "color=gray:s=640x480:r=30:d=4,format=yuv420p,geq=lum='$LUM':cb='if($HEAD_CHROMA\,118\,124)':cr='if($HEAD_CHROMA\,150\,126)',noise=alls=5:allf=t" \
  -pix_fmt yuv420p -f yuv4mpegpipe -
