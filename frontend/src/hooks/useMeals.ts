import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  fetchMeals,
  fetchMealsCalendar,
  fetchMeal,
  createMeal,
  updateMeal,
  deleteMeal,
  addMealItem,
  updateMealItem,
  deleteMealItem,
  transcribeMeal,
  extractMealPhoto,
  type CreateMealInput,
  type MealType,
} from '../lib/api'
import { track } from '../lib/analytics'
import { queryKeys } from '../lib/queryKeys'

// ============================================================================
// Invalidation Helpers
// ============================================================================

function invalidateMealQueries(queryClient: QueryClient) {
  queryClient.invalidateQueries({ queryKey: queryKeys.meals.all })
  queryClient.invalidateQueries({ queryKey: queryKeys.meals.detailPrefix })
  queryClient.invalidateQueries({ queryKey: queryKeys.meals.calendarPrefix })
  queryClient.invalidateQueries({ queryKey: queryKeys.libraryPrefix })
}

function invalidateDeletedMealQueries(queryClient: QueryClient) {
  // Detail keys include calendarOwner, so remove the whole prefix.
  queryClient.removeQueries({ queryKey: queryKeys.meals.detailPrefix })
  invalidateMealQueries(queryClient)
}

// ============================================================================
// Query Hooks
// ============================================================================

interface MealsParams {
  start_date: string
  end_date: string
  meal_type?: MealType
  limit?: number
  offset?: number
  calendar_owner?: string
}

export function useMeals(params: MealsParams) {
  return useQuery({
    queryKey: queryKeys.meals.list(params),
    queryFn: () => fetchMeals(params),
    enabled: !!params.start_date && !!params.end_date,
  })
}

export function useMealsCalendar(year: number, month: number, calendarOwner?: string) {
  return useQuery({
    queryKey: queryKeys.meals.calendar(year, month, calendarOwner),
    queryFn: () => fetchMealsCalendar(year, month, calendarOwner),
    enabled: !!year && !!month,
  })
}

export function useMeal(mealId: string | null, calendarOwner?: string) {
  return useQuery({
    queryKey: queryKeys.meals.detail(mealId, calendarOwner),
    queryFn: () => fetchMeal(mealId!, calendarOwner),
    enabled: !!mealId,
  })
}

// ============================================================================
// Mutation Hooks
// ============================================================================

export function useTranscribeMeal(calendarOwner?: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ audioBlob, mealDate }: { audioBlob: Blob; mealDate?: string }) =>
      transcribeMeal(audioBlob, calendarOwner, mealDate),
    onSuccess: () => {
      track('meal_logged', { source: 'voice' })
      invalidateMealQueries(queryClient)
    },
  })
}

export function useCreateMeal(calendarOwner?: string) {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ data }: { data: CreateMealInput; source?: 'manual' | 'photo' }) =>
      createMeal(data, calendarOwner),
    onSuccess: (_meal, variables) => {
      track('meal_logged', { source: variables.source ?? 'manual' })
      invalidateMealQueries(queryClient)
    },
  })
}

/**
 * Extract an editable meal preview from a photo. This does not create a meal,
 * so there is nothing to invalidate.
 */
export function useExtractMealPhoto() {
  return useMutation({
    mutationFn: (file: File) => extractMealPhoto(file),
  })
}

export function useUpdateMeal() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({
      mealId,
      data,
    }: {
      mealId: string
      data: {
        meal_type?: MealType
        meal_date?: string
        meal_time?: string
        transcription?: string
      }
    }) => updateMeal(mealId, data),
    onSuccess: () => {
      // Do not setQueryData here: the detail key includes calendarOwner, so
      // writing an owner-less key would leave the visible entry stale.
      invalidateMealQueries(queryClient)
    },
  })
}

export function useDeleteMeal() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (mealId: string) => deleteMeal(mealId),
    onSuccess: () => invalidateDeletedMealQueries(queryClient),
  })
}

export function useAddMealItem() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ mealId, data }: { mealId: string; data: { name: string; portion?: string } }) =>
      addMealItem(mealId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.meals.detailPrefix })
      queryClient.invalidateQueries({ queryKey: queryKeys.meals.calendarPrefix })
      queryClient.invalidateQueries({ queryKey: queryKeys.libraryPrefix })
    },
  })
}

export function useUpdateMealItem() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({
      mealId,
      itemId,
      data,
    }: {
      mealId: string
      itemId: string
      data: { name?: string; portion?: string }
    }) => updateMealItem(mealId, itemId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.meals.detailPrefix })
    },
  })
}

export function useDeleteMealItem() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: ({ mealId, itemId }: { mealId: string; itemId: string }) =>
      deleteMealItem(mealId, itemId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.meals.detailPrefix })
      queryClient.invalidateQueries({ queryKey: queryKeys.meals.calendarPrefix })
      queryClient.invalidateQueries({ queryKey: queryKeys.libraryPrefix })
    },
  })
}
