import{register}from"node:module";import{pathToFileURL}from"node:url";process.env.HL_ROOT=pathToFileURL(process.cwd()+"/before/").href;register(pathToFileURL("./hook.mjs").href);
