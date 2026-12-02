import { createRouter, createWebHistory } from 'vue-router';
import OpportunityBoardView from '@/views/OpportunityBoardView.vue';
import OpportunityDiscoveryView from '@/views/OpportunityDiscoveryView.vue';
import ModelsAndCollectionView from '@/views/ModelsAndCollectionView.vue';
import DraftsAndTestsView from '@/views/DraftsAndTestsView.vue';

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'opportunities',
      component: OpportunityBoardView,
    },
    {
      path: '/discovery',
      name: 'discovery',
      component: OpportunityDiscoveryView,
    },
    {
      path: '/models',
      name: 'models',
      component: ModelsAndCollectionView,
    },
    {
      path: '/drafts',
      name: 'drafts',
      component: DraftsAndTestsView,
    },
  ],
});
