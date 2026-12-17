#!/bin/bash

# Path to your wallpaper folder
WP_FOLDER="$HOME/Pictures/Wallpaper"
BLUR_CACHE="/tmp/niri-overview-blur.jpg"
# Time to wait in seconds (e.g., 600 seconds = 10 minutes)
WAIT_TIME=600

while true; do
    # Pick a random image from the folder
    IMG=$(find "$WP_FOLDER" -type f \( -name "*.jpg" -o -name "*.png" \) | shuf -n 1)
     
		#blur wallpaper
		magick "$IMG" -blur 20x20 "${BLUR_CACHE}.tmp.jpg"
		mv "${BLUR_CACHE}.tmp.jpg" "$BLUR_CACHE"
    # Start new swaybg instance
    swaybg -i "$BLUR_CACHE" -m fill &
    
    # Wait for the old swaybg process to be identified and killed
    sleep 1
    kill $OLD_PID 2>/dev/null
    
    # Save current PID as old PID for the next cycle
    OLD_PID=$!
    
    # Wait for the specified time interval
    sleep "$WAIT_TIME"
done
