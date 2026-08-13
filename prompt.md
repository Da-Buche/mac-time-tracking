Can you update main.py so that when run as a script, it processes the output of the following bash command :
```bash
pmset -g log | grep -Eio '.*(created|timedout) userisactive'
```

Output looks like :
```text
▶ pmset -g log | grep -Eio '^.*(created|timedout) userisactive'
2026-08-06 11:25:11 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 11:26:22 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 11:28:25 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 11:29:18 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 11:33:17 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 11:33:18 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 11:35:52 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 11:38:55 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 11:40:56 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 11:41:36 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 11:46:20 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 11:52:56 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 11:58:01 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 11:59:46 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 13:29:44 +0200 Assertions          	PID 540(powerd) Created UserIsActive
2026-08-06 13:29:46 +0200 Assertions          	PID 603(loginwindow) Created UserIsActive
2026-08-06 13:31:45 +0200 Assertions          	PID 540(powerd) TimedOut UserIsActive
2026-08-06 13:32:24 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 14:19:18 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 14:21:29 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 14:25:28 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 15:55:07 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
2026-08-06 16:12:08 +0200 Assertions          	PID 601(WindowServer) Created UserIsActive
2026-08-06 16:12:09 +0200 Assertions          	PID 603(loginwindow) Created UserIsActive
2026-08-06 16:37:33 +0200 Assertions          	PID 601(WindowServer) TimedOut UserIsActive
...
```

The processed data goes into .csv files placed in 
$WORKDIR/time-tracking/<year>/<month>.csv
WORKDIR defaults to ~/Documents/ if shell variable is not defined.

The script should report UserIsActive timeframes as in,out pairs in a .csv
```csv
date, total, UTC, in0, out0, in1, out1, in2, out2, in3, out3, in4, out4, ... , outN
2026-08-06, 08:26, +0200, 11:25, 12:00, ...
```

Adapt the header column so it has in0,out0 ... inN,outN statements where N is the maximum this month.

Total is the sum of userisactive timeframes in hours:minutes.
The output csv values are always in HH:MM 24 hours format.

The script should consider shell variable MERGE_THRESHOLD (which defaults to 15).
It is the number of minutes required to separate two timeframes, below that merge them.

For each day:
- ignore all the first 'timedout' statements until the first 'created' one is found.
- ignore all the last 'created' statements after the last 'timedout' one is found.
- support successive 'timedout' or 'created' statements even if they dont alternate: for successive 'created' statements, always consider the first one, for successive 'timedout' statements, always consider the last one.

But be careful, if a timeframe spans two days.
In this case consider it as a 'timedout' statement at 23:59 on the ending day and a 'created' statement at 00:00 on the next day.

The target .csv will probably exist (as this script will be run several times per week) and `pmset` logs the last 168 hours.
Always merge the existing timeframes with the newly compiled ones and recompute the daily total.

Please write concise and proper Python code with short docstrings and arguments types.
Place a few comments only when useful but be concise!
Do not detail the arguments in the docstring, again, be concise!