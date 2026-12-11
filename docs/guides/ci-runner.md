# A CI runner of your own

CI can run on a machine of yours instead of GitHub's. This guide sets up one runner, then more on the same machine. Every step here failed for us once before it worked; the last part lists those failures and their fixes.

When to do this, and what it risks: see "A runner of your own" in `docs/guides/the-gate.md`. Read the risks first. In short: only for a private repository whose members you trust, and on a machine that does nothing else.

## What you need

- A machine with Ubuntu 24.04 and Docker. It needs only outgoing internet. This guide is for Linux only: its commands (`usermod`, `svc.sh` as a system service, `systemctl`) do not work on macOS.
- For each runner about 2 processor cores, 2 GB of memory and 20 GB of disk. That is what one of our jobs used. A machine with 8 cores and 16 GB holds two runners with room to spare.
- A user on that machine for the runner. Best is a user of its own without administrator rights. The steps with `sudo` are done by an administrator.
- Administrator rights on the repository, for the token and the repository variable.

## 1. The first runner: follow GitHub's page

In the repository: Settings → Actions → Runners → **New self-hosted runner**, then Linux and x64. The page shows two blocks of commands, "Download" and "Configure". Run them on the machine as the runner's user, as they are shown. They make a folder `actions-runner`, download the runner program, check it, unpack it, and register it:

```
./config.sh --url https://github.com/<owner>/<repository> --token <token>
```

The token is on that page. It works for one hour and for more than one runner.

`./factory-setup` sets the repository variable `CI_RUNNER` for you once a runner with the label `self-hosted` is online.

`config.sh` asks four questions. Press Enter for the group. Give the runner a name you will know again, for example `ci-1`; the default is the machine's name. Press Enter for more labels and for the work folder. It ends with "Runner successfully added".

Every runner gets the label `self-hosted`. That label is enough for this guide.

Do not go on with the page's last step, `./run.sh`, except to try it once. It runs the runner in your terminal, and the runner stops when the terminal closes. Step 3 is the lasting way.

## 2. Let the runner's user use Docker

Our jobs run in a container, so the runner must be allowed to start one:

```
sudo usermod -aG docker <user>
```

The right counts only in a new login. Log out and in again, then check as that user: `docker ps` must print a table and no error.

## 3. Keep it running after the terminal closes

In the runner's folder, install it as a service. The service starts with the machine and runs as the user who owns the folder:

```
sudo ./svc.sh install
sudo ./svc.sh start
sudo ./svc.sh status
```

The status must say "active (running)", and the Runners page on GitHub shows the runner as **Idle**. From now on never start `./run.sh` by hand.

If you did step 2 after this step, stop and start the service once (`sudo ./svc.sh stop`, then `start`): a running service keeps its old rights.

## 4. Empty the folders before every job

GitHub's own machines are new for every job. Yours is not. Our jobs run as the administrator inside the container, and they leave files in two folders that the runner's user cannot remove:

- the work folder, where the repository is checked out;
- a home folder that all container jobs of one runner share (`_work/_temp/_github_home`). The tools a job installs stay there, so the next job does not start on an empty machine.

Save this as `clean-workspace.sh` in the runner's folder and make it runnable (`chmod +x clean-workspace.sh`):

```sh
#!/bin/sh
# Runs before every job. Empties what the job before left behind.
for dir in "${GITHUB_WORKSPACE:-}" "${RUNNER_TEMP:-}/_github_home"; do
  [ -n "$dir" ] && [ -d "$dir" ] || continue
  docker run --rm -v "$dir":/w ubuntu:24.04 sh -c "find /w -mindepth 1 -delete" || true
done
exit 0
```

Name it in the file `.env` of the runner's folder, with the full path, on a line of its own:

```
ACTIONS_RUNNER_HOOK_JOB_STARTED=/home/<user>/actions-runner/clean-workspace.sh
```

The runner reads `.env` only when it starts. Stop and start the service.

## 5. More runners on the same machine

One runner does one job at a time, and the others wait. A second runner lets two jobs run side by side.

Each runner needs its own folder and a name of its own. Nothing else is shared, so two runners do not disturb each other: each has its own work folder and home folder, and each job has its own container and network.

```
mkdir ~/actions-runner-2 && cd ~/actions-runner-2
tar xzf ~/actions-runner/actions-runner-linux-x64-<version>.tar.gz
./config.sh --url https://github.com/<owner>/<repository> --token <token> --name ci-2
```

Take a new token from GitHub's page if the old one is more than an hour old. Without `--name`, `config.sh` offers the machine's name again and then says "A runner exists with the same name" and asks whether to replace it. Answer **N** and type another name. **Y** removes your first runner from the repository.

Then do steps 3 and 4 again in the new folder: copy `clean-workspace.sh` into it, write the line in its `.env` with the path of **this** folder, and only then run `sudo ./svc.sh install` and `sudo ./svc.sh start`. Each folder gets a service of its own.

The repository needs no change. GitHub gives a waiting job to whichever runner is free.

## 6. Point CI at the runners

Settings → Secrets and variables → Actions → Variables → New repository variable:

- Name: `CI_RUNNER`
- Value: `self-hosted`

Every Linux job then runs on your runners. Delete the variable and they run on GitHub's machines again.

One job cannot move: the macOS job of `setup-check` runs only on GitHub's own Mac. It is off by default. A second repository variable, `CI_MACOS`, turns it on: `release` runs it on the release pull request only, `on` also on every push to main and every night. If GitHub does not start jobs for you, delete the variable (or set it to `off`): macOS is then not checked. The starter's own repository sets `release`.

## 7. Check

1. The Runners page lists every runner as Idle.
2. Run CI on a pull request **twice**. The first job on a new runner finds empty folders and can pass where the second fails. Only the second run proves step 4.
3. In the log of `setup-check`, the step "Install with one command" must end with a line "New on this machine:" that names tools, not "nothing".

## If something fails

| What you see | Cause | Fix |
|---|---|---|
| A job fails in seconds: `permission denied while trying to connect to the docker API` | The runner's user may not use Docker, or the service started before it got the right | Step 2, then stop and start the service |
| Downloads inside a job end in `Connection timed out`, but they work on the machine itself | Packet size. See below | The Docker setting below |
| `EACCES: permission denied` at checkout | Files of the job before, owned by the administrator | Step 4 |
| `setup-check` fails with "gitleaks is still there", and its installer said "New on this machine: nothing" | The shared home folder still holds the tools of the job before | Step 4; check that the script names `_github_home` |
| A job waits and never starts | No runner is online, or `CI_RUNNER` names a label no runner has | Steps 3 and 6 |
| Jobs stop when you close the terminal | The runner was started with `./run.sh` | Step 3 |

**Packet size.** Some networks, for example many virtual machines in a cloud, carry packets smaller than the usual 1500 bytes. `ip link` shows the size of the machine's network card as `mtu`. The runner makes a new Docker network for every job, and a new network takes 1500 unless Docker is told the smaller number. Packets that are too large are then dropped, and downloads hang. If your `mtu` is below 1500, put it into `/etc/docker/daemon.json` (here 1442), for the default network and for new ones:

```json
{
  "mtu": 1442,
  "default-network-opts": {
    "bridge": { "com.docker.network.driver.mtu": "1442" }
  }
}
```

Check the file with `sudo dockerd --validate --config-file /etc/docker/daemon.json`, then run `sudo systemctl restart docker`. This restarts every container on that machine.

## What runs on it by itself

- **No caches.** With `CI_RUNNER` set, the cache steps of `factory-check`, `factory-nightly` and `mutation` do not run: the script of step 4 empties the home folder before every job, so a saved cache would only cost upload time. On GitHub's own machines only `main`'s own set-up writes the caches, never a pull request, because a cache hit skips the tools' checksums ([the-gate.md, "Caches"](the-gate.md#caches)).
- **Never the release job.** `release.yml` holds the only write token of the workflows (`contents: write`, `checks: read`), and it starts by itself after `factory-check` of every push to `main` where `FACTORY_RELEASE` is `on`. It always runs on GitHub's own machine (`runs-on: ubuntu-24.04`), whatever `CI_RUNNER` says: this runner also runs pull requests' code, so the write token never reaches it, and `gh` need not be installed here.

## Remove a runner

In its folder: `sudo ./svc.sh stop`, `sudo ./svc.sh uninstall`, then `./config.sh remove --token <token>` with a token from the runner's page on GitHub. Then delete the folder.

## Not verified

- macOS and Windows runners. The macOS job of `setup-check` stays on GitHub's machine.
- More than two runners on one machine.
- How GitHub charges for a runner of your own. Read its price page.
