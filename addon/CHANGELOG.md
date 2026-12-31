# Changes

## 0.1.2

- New in the panel, Settings: choose **who gets the messages** (every phone with Home Assistant's app is listed) and whether several visits are **separate messages** or **one stack**. A change counts at once.
- Every phone has its own messages: what is swiped away or opened on one phone stays on the others.
- A tap on a message now also shows the visit to people whose account is no administrator (only the visit, not the panel).
- Heavy rain or fog in the infrared light of many cameras can be more than a small chip can judge. The detection now always judges the newest picture of each camera instead of working through a queue, so it stays a few seconds behind at most.

## 0.1.1

- New in the panel, Settings: **Phone messages**. "Ours and Reolink's" (as before) lets you compare the two; "Only ours" keeps Reolink's notifications about people (and vehicles, where this app reports them) quiet while this detection is in charge. If it or Home Assistant fails, they come back by themselves.
- Android: the newest message opens by itself with its picture large. Messages of different visits are no longer put in one group, which Android keeps closed.

## 0.1.0

First public version.
