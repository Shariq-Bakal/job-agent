#!/bin/bash
cd ~/Desktop/job-agent
trap 'echo "Stopping..."; kill 0' EXIT INT TERM
PORT=8010 ./backend/run.sh &
(cd frontend && npm run dev) &
echo "Backend: http://localhost:8010   Dashboard: http://localhost:3000"
wait
