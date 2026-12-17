<script setup lang="ts">
import ToolRouterView from '@/components/organisms/layout/ToolRouterView.vue';
</script>

<template>
  <!--
    Pass-through layout for the `:unit/:year` workspace route. The workspace is
    loaded by the global `workspaceGuard`, so this page only hosts the child
    view. A page of a tool that the deployment hides shows a notice (#3429).
  -->
  <ToolRouterView />
</template>
