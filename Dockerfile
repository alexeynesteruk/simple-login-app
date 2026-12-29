# Install npm packages
ARG NODE_IMAGE=node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33
FROM ${NODE_IMAGE} AS npm
WORKDIR /code
COPY ./static/package*.json /code/static/
RUN cd /code/static && npm ci --omit=dev

FROM ubuntu:22.04

ARG UV_VERSION="0.14.0"
ARG UV_HASH_AMD64="5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9"
ARG UV_HASH_ARM64="8c02faed8eca1fba99194a9ee56c4795ff78d894bb28559cc2898257d7a88fef"

# Keeps Python from generating .pyc files in the container
ENV PYTHONDONTWRITEBYTECODE=1
# Turns off buffering for easier container logging
ENV PYTHONUNBUFFERED=1
# Precompile installed dependencies to .pyc so containers don't compile them on every start
ENV UV_COMPILE_BYTECODE=1
# Install the managed Python outside /root so a non-root SL_UID can execute it
ENV UV_PYTHON_INSTALL_DIR=/opt/uv/python


WORKDIR /code

# Copy dependency files
COPY pyproject.toml uv.lock .python-version ./

# Install deps
RUN case "$(dpkg --print-architecture)" in \
        amd64) arch=x86_64; hash="$UV_HASH_AMD64" ;; \
        arm64) arch=aarch64; hash="$UV_HASH_ARM64" ;; \
        *) echo "Unsupported architecture" >&2; exit 1 ;; \
    esac \
    && apt-get update \
    && apt-get install -y curl netcat-traditional gcc python3-dev gnupg git libre2-dev build-essential pkg-config cmake ninja-build bash clang swaks \
    && curl -fsSL "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-${arch}-unknown-linux-gnu.tar.gz" > uv.tar.gz \
    && echo "${hash}  uv.tar.gz" | sha256sum -c - \
    && tar xf uv.tar.gz -C /usr/bin --strip-components=1 \
    && rm -f uv.tar.gz \
    && uv python install `cat .python-version` \
    && export CMAKE_POLICY_VERSION_MINIMUM=3.5 \
    && uv sync --locked --no-dev \
    && apt-get autoremove -y \
    && apt-get purge -y curl netcat-traditional build-essential pkg-config cmake ninja-build python3-dev clang\
    && apt-get autoremove -y \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Generate flanker's PLY parser tables (*_parsetab.py) at build time. Otherwise flanker
# tries to write them into site-packages on every start.
RUN /code/.venv/bin/python -c "import compileall, os, flanker.addresslib._parser.parser as p; compileall.compile_dir(os.path.dirname(p.__file__), quiet=1)"

# Copy code
COPY . .

# copy npm packages
COPY --from=npm /code /code

ENV PATH="/code/.venv/bin:$PATH"

# Precompile application code (.venv is already compiled by uv sync)
RUN python -m compileall -q -j 0 -x '/code/(\.venv|static)/' /code

EXPOSE 7777

# Runs as root unless SL_UID (and optionally SL_GID) is set, in which case the
# command is executed as that UID/GID
ENTRYPOINT ["/code/scripts/docker-entrypoint.sh"]

#gunicorn wsgi:app -b 0.0.0.0:7777 -w 2 --timeout 15 --log-level DEBUG
CMD ["gunicorn","wsgi:app","-b","0.0.0.0:7777","-w","2","--timeout","15"]
