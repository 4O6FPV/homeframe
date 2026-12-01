# TEST ONLY (tools/updater-e2e/run.sh): a fake "release" of the server, made
# from a server image built here (deploy/Dockerfile, target runtime). It says
# it is VERSION and, as a new version's migration would, writes a mark into
# the data volume when it starts. MODE=broken never becomes healthy.
ARG BASE=hf-e2e/server:base
FROM ${BASE}
ARG VERSION
ARG MODE=ok
USER root
RUN f="$(python -c 'import homeframe, os; print(os.path.join(os.path.dirname(homeframe.__file__), "__init__.py"))')" \
    && sed -i "s/^__version__ = .*/__version__ = \"${VERSION}\"/" "$f" \
    && python -c "import homeframe, sys; sys.exit(homeframe.__version__ != '${VERSION}')"
COPY release-entry.sh /usr/local/bin/e2e-release-entry
RUN chmod 0755 /usr/local/bin/e2e-release-entry
USER homeframe
ENV E2E_VERSION=${VERSION} E2E_MODE=${MODE}
LABEL org.homeframe.e2e.version=${VERSION}
ENTRYPOINT ["/usr/local/bin/e2e-release-entry"]
CMD ["python", "-m", "homeframe"]
