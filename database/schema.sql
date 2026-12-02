-- ====================================================================
-- GESTURE-CONTROLLED VIRTUAL MOUSE — SUPABASE DATABASE SCHEMA
-- ====================================================================
-- This SQL script sets up the PostgreSQL database schema for the
-- Virtual Mouse application on Supabase Cloud, including Row Level
-- Security (RLS) policies for complete user data isolation.
-- ====================================================================

-- 1. PROFILES TABLE
-- Extends Supabase auth.users with public profile metadata
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID REFERENCES auth.users(id) ON DELETE CASCADE PRIMARY KEY,
    full_name TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- Enable Row Level Security
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

-- Profiles RLS Policies:
-- Users can view their own profile only
CREATE POLICY "Users can view their own profile"
    ON public.profiles
    FOR SELECT
    USING (auth.uid() = id);

-- Users can insert their own profile
CREATE POLICY "Users can insert their own profile"
    ON public.profiles
    FOR INSERT
    WITH CHECK (auth.uid() = id);

-- Users can update their own profile
CREATE POLICY "Users can update their own profile"
    ON public.profiles
    FOR UPDATE
    USING (auth.uid() = id)
    WITH CHECK (auth.uid() = id);


-- 2. GESTURE HISTORY TABLE
-- Logs individual gestures recognized, actions executed, and screenshot attachments
CREATE TABLE IF NOT EXISTS public.gesture_history (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id UUID REFERENCES auth.users(id) ON DELETE CASCADE NOT NULL,
    gesture TEXT NOT NULL,
    action TEXT NOT NULL,
    session_id TEXT DEFAULT 'default',
    screenshot_path TEXT DEFAULT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()) NOT NULL
);

-- Backward-compatibility column addition if table already exists
ALTER TABLE public.gesture_history ADD COLUMN IF NOT EXISTS screenshot_path TEXT DEFAULT NULL;

-- Enable Row Level Security
ALTER TABLE public.gesture_history ENABLE ROW LEVEL SECURITY;

-- Gesture History RLS Policies:
-- Users can select only their own gesture history records
CREATE POLICY "Users can select own gesture history"
    ON public.gesture_history
    FOR SELECT
    USING (auth.uid() = user_id);

-- Users can insert their own gesture history records
CREATE POLICY "Users can insert own gesture history"
    ON public.gesture_history
    FOR INSERT
    WITH CHECK (auth.uid() = user_id);

-- Users can delete their own gesture history records
CREATE POLICY "Users can delete own gesture history"
    ON public.gesture_history
    FOR DELETE
    USING (auth.uid() = user_id);

-- 3. INDEXES FOR PERFORMANCE
-- Fast lookup by user and chronological ordering
CREATE INDEX IF NOT EXISTS idx_gesture_history_user_created 
    ON public.gesture_history (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_gesture_history_session 
    ON public.gesture_history (session_id);

-- 4. AUTOMATIC PROFILE CREATION TRIGGER (Optional on Supabase)
-- Automatically creates a profiles row when a new user signs up in auth.users
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER AS $$
BEGIN
    INSERT INTO public.profiles (id, full_name, created_at, updated_at)
    VALUES (
        new.id,
        COALESCE(new.raw_user_meta_data->>'full_name', ''),
        now(),
        now()
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN new;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;

-- Trigger definition on auth.users
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

-- 5. SUPABASE STORAGE BUCKET & USER-ISOLATED RLS POLICIES
-- Create private storage bucket for user screenshots
INSERT INTO storage.buckets (id, name, public)
VALUES ('screenshots', 'screenshots', false)
ON CONFLICT (id) DO NOTHING;

-- Storage RLS: Users can only upload screenshots to their own user-scoped directory: screenshots/<user_id>/...
CREATE POLICY "Users can upload own screenshots"
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'screenshots' AND
        (storage.foldername(name))[1] = auth.uid()::text
    );

-- Storage RLS: Users can only view screenshots in their own user-scoped directory
CREATE POLICY "Users can view own screenshots"
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'screenshots' AND
        (storage.foldername(name))[1] = auth.uid()::text
    );

-- Storage RLS: Users can only delete screenshots in their own user-scoped directory
CREATE POLICY "Users can delete own screenshots"
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'screenshots' AND
        (storage.foldername(name))[1] = auth.uid()::text
    );


