# Homeyard catalog

The apps in the store of [Homeyard](https://github.com/homeyardapp/homeyard), a web dashboard for the Docker containers on a home server.

Homeyard downloads this repository once a day. What is merged into `main` is offered to everyone who uses Homeyard, without a new version of it. Installed apps are only updated when their user chooses to.

## An app

Each folder in `apps` is an app, and is named after its id:

```text
apps/miniflux/
├── app.yml               what the store shows
├── docker-compose.yml    what runs
└── home.webp             a screenshot
```

### app.yml

Needed for every app:

  * `id`: the name of the folder
  * `name`, `tagline`, `description` and `website`
  * `version`: that of the image, in quotes
  * `changes_url`: its release notes
  * `logo`: the address of the project's own icon, for the store. Take a square one that is clear on a light tile, from its repository at the tag of a version. The label `homeyard.logo` of `server` has the same address, for the home screen. Gitea, Immich and Uptime Kuma have none, as Homeyard draws those
  * `port`: the one to open it on, from 1024 to 65535. The next free one is used when it is taken
  * `screenshots`: a list with the `file`, and a `text` that says what it shows. They are `.webp` files of 1280 by 800. Make them yourself with made-up content, or with works that are in the public domain or have a license that allows it, such as the films of the Blender Foundation. List those in a `CREDITS.md` in the same folder, with their makers, sources and licenses

Optional:

  * `login`: the `username` and `password` to show, such as `admin` and `${APP_PASSWORD}`
  * `environment`: describes variables, see below
  * `folders`: those that users can pick a folder of their own for, see below
  * `gpu`: what the app uses a graphics card for, when it can, and how to turn that on in the app. Homeyard then offers to let `server` use those of the machine, and adds what is needed to the Compose file. Don't put `devices` in it yourself, as the app then wouldn't start without a card
  * `categories`: a list
  * `note`: something to know before installing it
  * `setup_url`: instructions
  * `major_steps: true`: for an app that can't skip a major version
  * `host_network: true`: for an app with `network_mode: host`, which needs an exception, see below
  * `requires_homeyard`: the oldest version of Homeyard that it works with, such as `"0.2.0"`. Older ones show the app, but ask to update Homeyard first. Set this when an app uses something that was added to Homeyard later

### docker-compose.yml

Homeyard sets these variables:

  * `APP_BIND` and `APP_PORT`: the address and port to publish the web page on
  * `APP_TIMEZONE`: the timezone of the machine
  * `APP_UID` and `APP_GID`: the user that Homeyard runs as
  * `APP_PASSWORD` and `APP_SECRET`: generated for each app, and the same when it is installed again

And these are the rules:

  * The service that is opened is named `server`, with the port `"${APP_BIND}:${APP_PORT}:…"`
  * Images have the tag of a version, and are there for both amd64 and arm64
  * Data is in named volumes, so it can be kept when the app is uninstalled. Homeyard replaces one when the user picks a folder for it
  * `server` runs as `APP_UID` and `APP_GID` when it has `folders`, so all apps can use the same files. If that can't work, the description of the folder says who owns the files
  * Each service has `restart: unless-stopped` and the label `homeyard.name`. One that isn't for the home screen, such as a database, also has `homeyard.helper: "true"`
  * Nothing that gives an app control of the machine, such as `privileged` or the socket of Docker

Home Assistant is an exception, as it needs `privileged`, the network of the machine and D-Bus to find and use devices. Exceptions are in `ALLOWED` in `check.py`, for each app. The `note` of such an app has to say what it can do. One with `network_mode: host` has no `ports`, and is always on its own `port`. It also needs `host_network: true` in `app.yml`, and the label `homeyard.web_port` with that port, so Homeyard can open it.

Don't raise the major version of a database. Most can't read the data of an older one.

### Variables

The page of an app asks for the variables under `environment` in the Compose file. Those with `APP_PORT`, `APP_BIND` or `APP_SECRET` in them can't be changed, and neither can those of a `homeyard.helper`.

The `environment` in `app.yml` describes them by their name. One that isn't in the Compose file is offered as well, and set for `server`. Each can have:

  * `description`: what it is for
  * `example`: a value to show, when it isn't in the Compose file
  * `secret: true`: hides what is typed. This isn't needed for `APP_PASSWORD`
  * `username: true`: this is the username of `login`
  * `managed`: why it can't be changed

### Folders

The `folders` in `app.yml` are paths in the `server` service that can be connected to a folder on the machine:

```yaml
folders:
  - {path: /data, description: Your photos and videos, data: true}
  - {path: /music, description: The music to play, read_only: true}
```

  * `path` and `description` are needed
  * `data: true`: the app keeps its own files there. It also needs a named volume for that path, which is used when no folder is picked. Users can pick a folder when installing the app, or let Homeyard move the files to one later
  * `read_only: true`: the app can't change what is in it
  * `standard`: the folder of the user that Homeyard fills in when installing the app: `photos`, `movies`, `shows`, `music`, `documents`, or `files` for the one that has all of them. Without `data`, a path that ends with such a name doesn't need it. Leave it out when the app manages the files itself, such as Immich, as others shouldn't change those

One without `data` is extra, and has no volume. Don't list databases, as those belong in a volume. And don't remove or move a path with `data` later, as those who picked a folder for it then can't update.

## Add an app with Claude

The repository of Homeyard has a skill that does all of this: `/add-app` with the name of an app, in Claude Code. It needs this repository next to that one. Look at the result before merging it.

## Try and check it

Start Homeyard with your copy of this repository, which it then reads every time:

```sh
CATALOG_PATH=../homeyard-catalog mix phx.server
```

Install the app, use it, and update it from the version before. Then run the checks, which also run for every pull request:

```sh
./check.py
```

Images that were fine are remembered in `.checked-images.json`, as Docker Hub limits how many can be looked up in an hour. Delete that file to look them all up again.

## License

The files in this repository are under the MIT license. The apps have licenses of their own.
