import * as BackgroundTask from "expo-background-task";
import * as TaskManager from "expo-task-manager";
import { checkForNotifications } from "./checks";

/**
 * Optional background check for new notifications (ADR 0018). Defined at load time (required by the OS);
 * registered only when the owner turns "Background checks" on. The OS decides when it runs (15 minutes at the
 * earliest on Android; iOS may wait much longer).
 */
export const BACKGROUND_TASK = "jarvis-notification-check";

TaskManager.defineTask(BACKGROUND_TASK, async () => {
  try {
    await checkForNotifications();
    return BackgroundTask.BackgroundTaskResult.Success;
  } catch {
    return BackgroundTask.BackgroundTaskResult.Failed;
  }
});

export async function setBackgroundChecks(on: boolean): Promise<void> {
  const registered = await TaskManager.isTaskRegisteredAsync(BACKGROUND_TASK);
  if (on && !registered) await BackgroundTask.registerTaskAsync(BACKGROUND_TASK, { minimumInterval: 15 });
  if (!on && registered) await BackgroundTask.unregisterTaskAsync(BACKGROUND_TASK);
}
